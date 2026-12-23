"""Lazy, bounded pool of Harness sessions."""
from __future__ import annotations

import threading
import time

_INACTIVE = {"sleeping", "exited"}


class SessionPool:
    def __init__(self, factory, max_live: int = 4, idle_seconds: float = 1800):
        if max_live < 1:
            raise ValueError("max_live 必须至少为 1")
        self._factory = factory
        self._max_live = max_live
        self._idle_seconds = idle_seconds
        self._sessions = {}
        self._permissions = {}
        self._models = {}
        self._activity = {}
        self._lock = threading.RLock()

    def session(self, project_id, agent):
        with self._lock:
            return self._sessions.get((project_id, agent))

    def permission(self, project_id, agent) -> str:
        with self._lock:
            return self._permissions.get((project_id, agent), "ask")

    def model(self, project_id, agent) -> str | None:
        with self._lock:
            return self._models.get((project_id, agent))

    def _last_activity(self, key, session):
        return max(self._activity.get(key, 0), getattr(session, "last_activity_at", 0))

    def _sleep(self, session, cutoff):
        sleep = getattr(session, "_sleep_if_idle", None)
        if sleep is not None:
            return sleep(cutoff)
        if session.state() == "ready":
            session.stop()
            return True
        return False

    def _reserve(self):
        active = [(key, session) for key, session in self._sessions.items() if session.state() not in _INACTIVE]
        if len(active) < self._max_live:
            return True
        cutoff = time.time()
        active.sort(key=lambda pair: self._last_activity(*pair))
        return any(self._sleep(session, cutoff) for key, session in active
                   if self._last_activity(key, session) <= cutoff)

    def start(self, project_id, agent, resume=True) -> bool:
        with self._lock:
            if not self._start((project_id, agent), resume) and self.session(project_id, agent) is None:
                raise RuntimeError("会话池已满，当前没有可休眠的会话")
            session = self.session(project_id, agent)
            return session.state() not in _INACTIVE

    def _start(self, key, resume):
        session = self._sessions.get(key)
        if session is not None and session.state() not in _INACTIVE:
            return True
        if not self._reserve():
            return False
        permission, model = self.permission(*key), self.model(*key)
        if session is None or session.permission != permission or session.model != model:
            session = self._factory(*key, permission, model)
            self._sessions[key] = session
        self._activity[key] = time.time()
        session.start(resume=resume)
        return session.state() not in _INACTIVE

    def send(self, project_id, agent, text, mode="send", attachments=None) -> bool:
        if not isinstance(text, str) or not (text.strip() or attachments) or mode not in ("send", "queue", "interrupt"):
            return False
        with self._lock:
            key = (project_id, agent)
            if not self._start(key, resume=True):
                return False
            options = {"attachments": attachments} if attachments else {}
            sent = self._sessions[key].send(text, mode=mode, **options)
            if sent:
                self._activity[key] = time.time()
            return sent

    def discard(self, project_id, agent):
        """换对话时丢掉旧会话对象；下次用到再按新的记录文件建。进程要先停。"""
        with self._lock:
            key = (project_id, agent)
            session = self._sessions.get(key)
            if session is not None and session.state() not in _INACTIVE:
                return False
            self._sessions.pop(key, None)
            return True

    def set_permission(self, project_id, agent, permission) -> bool:
        if permission not in ("ask", "full"):
            raise ValueError(f"无效的 Harness 权限：{permission}")
        with self._lock:
            key = (project_id, agent)
            if self.permission(*key) == permission:
                return False
            self._permissions[key] = permission
            session = self._sessions.get(key)
            if session is None or session.state() in _INACTIVE:
                return False
            session.stop()
            return self._start(key, resume=True)

    def set_model(self, project_id, agent, model, *, restart=True) -> bool:
        with self._lock:
            key = (project_id, agent)
            if model is None:
                self._models.pop(key, None)
            else:
                self._models[key] = model
            session = self._sessions.get(key)
            if not restart or session is None or session.state() in _INACTIVE or session.model == model:
                return False
            session.stop()
            return self._start(key, resume=True)

    def sweep(self, now: float | None = None) -> list[str]:
        cutoff = (time.time() if now is None else now) - self._idle_seconds
        with self._lock:
            return [key[1] for key, session in self._sessions.items()
                    if self._last_activity(key, session) <= cutoff and self._sleep(session, cutoff)]

    def stop_all(self) -> None:
        with self._lock:
            sessions = [threading.Thread(target=session.stop) for session in self._sessions.values()
                        if session.state() not in _INACTIVE]
            for worker in sessions:
                worker.start()
            for worker in sessions:
                worker.join()
