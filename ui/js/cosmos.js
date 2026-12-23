"use strict";
/* ── 代码星图 ─────────────────────────────────── */
const starfield = (() => {
  const canvas = $("starfield"), ctx = canvas.getContext("2d");
  const atlas = document.createElement("canvas"), ink = atlas.getContext("2d");
  // 远景尘星 / 驾驶舱星座 / 全天星座 / 近景星标 / 主星。数量以 1920×1080 为下限，更大的屏幕才按面积放大。
  const MID = ["{}","<>","[]","=>","::","0x","//","λ","Σ","∂","!=","&&"];
  const layers = [
    {count:110, size:[9], glyphs:["0","1",".",":","·","+","-"], speed:2, alpha:[.22,.40]},
    {count:40, size:[11,12,13], glyphs:MID, speed:4, alpha:[.45,.80], cluster:true},
    {count:70, size:[11,12,13], glyphs:MID, speed:3, alpha:[.40,.72], free:true},
    {count:10, size:[14], glyphs:["0x06","[OK]","<*>","::01","0xA4","{…}"], speed:6, alpha:[.55,.90], glow:true},
    {count:8, size:[16], glyphs:["◈","*","+"], speed:2.5, alpha:[.75,1], glow:true, primary:true}
  ];
  const hex = [..."0123456789ABCDEF"], cellWidth = 56, cellHeight = 24, columns = 24;
  const glyphs = new Map(), pointer = {x:-1000,y:-1000};
  const clusters = bays.map(bay => ({bay, x:0, y:0, tint:0, from:0, target:0, changed:0, stars:[]}));
  let stars = [], links = [], freeLinks = [], effects = [], mode = "dynamic", throttled = 0, slow = 0;
  let width = 0, height = 0, pixelRatio = 1, frame = 0, lastTick = 0, drawnAt = 0, activeAt = 0;
  let nextSymbolAt = 0, palette = {}, paletteDirty = true, geometryDirty = true, suspended = false;
  let released = false, hostHidden = false, saver = false, rush = null;
  const visible = () => !document.hidden && !suspended && !hostHidden && innerWidth > 0 && innerHeight > 0;
  // 画布按屏幕的真实缩放比例建，不再向上取整到 2 倍（125% 缩放时原来要多占一倍半的显存）。
  // 取到 1/8 的整数倍：图集的格子是 56×24，这样格子边界落在整像素上。
  // 省显存档固定按 100% 画：高缩放屏上字符星会略软一点，画布小到原来的几分之一。
  const backingRatio = () => saver ? 1 : Math.ceil(clamp(devicePixelRatio,1,2) * 8) / 8;
  // 看不见的时候把画布和图集占的显存还回去。星星的位置留着，回来时原样重画。
  function release() {
    if (released) return;
    canvas.width = canvas.height = 0;
    atlas.width = atlas.height = 0;
    released = true;
  }
  const dynamic = () => mode === "dynamic" && !motionPreference.matches && throttled < 2;
  const allowed = () => visible() && dynamic() && !!ctx && !!ink;
  const random = (lo, hi) => lo + Math.random() * (hi - lo);
  const pick = list => list[Math.floor(Math.random() * list.length)];
  const wrap = (value, limit) => ((value + 36) % (limit + 72) + limit + 72) % (limit + 72) - 36;
  function color(name, css) { return css.getPropertyValue(name).trim(); }
  function rebuildAtlas() {
    const css = getComputedStyle(document.documentElement);
    palette = {
      base:color("--star-ink", css), trail:color("--star-trail", css), gold:color("--star-gold", css),
      lineAlpha:Number(color("--star-line-alpha", css))
    };
    palette.cool = color("--star-cool", css);
    const inks = [["base",palette.base],["gold",palette.gold],["cool",palette.cool]];
    for (const cluster of clusters) {
      cluster.color = color("--char-" + cluster.bay.key, css);
      inks.push([cluster.bay.key,cluster.color]);
    }
    glyphs.clear();
    const entries = [];
    for (const layer of layers) {
      for (const size of layer.size) for (const glyph of layer.glyphs) {
        for (const [name, value] of inks) entries.push({size,glyph,name,value,glow:!!layer.glow});
      }
    }
    for (const glyph of hex) entries.push({size:13,glyph,name:"trail",value:palette.trail});
    atlas.width = columns * cellWidth * pixelRatio;
    atlas.height = Math.ceil(entries.length / columns) * cellHeight * pixelRatio;
    ink.setTransform(pixelRatio,0,0,pixelRatio,0,0);
    ink.textAlign = "center";
    ink.textBaseline = "middle";
    entries.forEach(({size,glyph,name,value,glow}, index) => {
      const x = index % columns * cellWidth, y = Math.floor(index / columns) * cellHeight;
      ink.font = size + 'px "Exo 2","Cascadia Code",monospace';
      ink.fillStyle = value;
      // 光晕只在建图集时画一次，每帧仍然只是 drawImage
      ink.shadowColor = glow ? value : "transparent";
      ink.shadowBlur = glow ? 8 : 0;
      ink.fillText(glyph, x + cellWidth/2, y + cellHeight/2);
      if (glow) ink.fillText(glyph, x + cellWidth/2, y + cellHeight/2);
      glyphs.set(size + ":" + name + ":" + glyph, [x * pixelRatio, y * pixelRatio]);
    });
  }
  function seedStars() {
    const scale = clamp(width * height / (1920 * 1080), 1, 1.9);
    const quality = throttled ? .5 : 1;
    for (const cluster of clusters) cluster.stars = [];
    stars = layers.flatMap((layer, depth) => Array.from({length:Math.round(layer.count * scale * quality)}, (_, index) => {
      const cluster = layer.cluster ? clusters[index % clusters.length] : null;
      const angle = random(0, Math.PI * 2), radius = Math.sqrt(Math.random());
      const star = {
        layer, cluster, glyph:pick(layer.glyphs), size:pick(layer.size),
        x:cluster ? Math.cos(angle) * radius * Math.min(196, width * .19) : random(0,width),
        y:cluster ? Math.sin(angle) * radius * Math.min(132, height * .19) : random(0,height),
        // 全天星座的星同速漂移，连线才不会被拉散
        px:0, py:0, vx:layer.free ? layer.speed : random(layer.speed,layer.speed + 2), vy:layer.free ? .55 : random(.42,.68),
        phase:random(0,Math.PI * 2), period:random(3000,9000),
        ink:layer.primary ? (index % 2 ? "gold" : "cool") : layer.glow ? (index % 3 ? "base" : "gold")
          : layer.free && index % 5 === 0 ? "cool" : "base"
      };
      if (cluster) cluster.stars.push(star);
      return star;
    }));
    links = clusters.flatMap(cluster => cluster.stars.flatMap((star,index) =>
      cluster.stars.slice(index + 1).filter(other => Math.hypot(star.x-other.x,star.y-other.y) < 94)
        .sort((a,b) => Math.hypot(star.x-a.x,star.y-a.y) - Math.hypot(star.x-b.x,star.y-b.y))
        .slice(0,2).map(other => [cluster,star,other])));
    const free = stars.filter(star => star.layer.free);
    freeLinks = free.flatMap((star,index) => free.slice(index + 1)
      .filter(other => Math.hypot(star.x-other.x,star.y-other.y) < 150)
      .sort((a,b) => Math.hypot(star.x-a.x,star.y-a.y) - Math.hypot(star.x-b.x,star.y-b.y))
      .slice(0,2).map(other => [star,other]));
  }
  function placeClusters() {
    clusters.forEach((cluster, index) => {
      const rect = cluster.bay.el.getBoundingClientRect(), right = index >= 2;
      const x = rect.width ? right ? rect.left : rect.right : width * (right ? .77 : .23);
      const y = rect.height ? rect.top + rect.height * .32 : height * (index % 2 ? .72 : .28);
      cluster.x = clamp(x, width * .12, width * .88);
      cluster.y = clamp(y, height * .12, height * .88);
    });
    geometryDirty = false;
  }
  function sprite(size, name, glyph, x, y, alpha) {
    const slot = glyphs.get(size + ":" + name + ":" + glyph);
    if (!slot || alpha <= 0) return;
    ctx.globalAlpha = alpha;
    ctx.drawImage(atlas, slot[0],slot[1],cellWidth*pixelRatio,cellHeight*pixelRatio,
      x - cellWidth/2,y - cellHeight/2,cellWidth,cellHeight);
  }
  // 主星：一圈柔光 + 十字星芒。只有 8 颗，直接画。
  function sparkle(star, alpha) {
    const color = star.ink === "gold" ? palette.gold : palette.cool, r = 22 + 6 * alpha;
    const glow = ctx.createRadialGradient(star.drawX,star.drawY,0,star.drawX,star.drawY,r);
    glow.addColorStop(0,color);
    // 用同色的 0 透明度收尾；写 transparent 会在亮色底上渐变出一圈灰
    glow.addColorStop(1,/^#[0-9a-f]{6}$/i.test(color) ? color + "00" : "rgba(255,255,255,0)");
    ctx.globalAlpha = .28 * alpha;
    ctx.fillStyle = glow;
    ctx.fillRect(star.drawX - r,star.drawY - r,r * 2,r * 2);
    ctx.globalAlpha = .55 * alpha;
    ctx.strokeStyle = color;
    ctx.beginPath();
    ctx.moveTo(star.drawX - r * .9,star.drawY); ctx.lineTo(star.drawX + r * .9,star.drawY);
    ctx.moveTo(star.drawX,star.drawY - r * .9); ctx.lineTo(star.drawX,star.drawY + r * .9);
    ctx.stroke();
  }
  function paint(now, dt) {
    if (released) return;
    if (geometryDirty) placeClusters();
    ctx.clearRect(0,0,width,height);
    ctx.lineWidth = .6;
    if (dt && now >= nextSymbolAt) {
      nextSymbolAt = now + random(2700,5400);
      const changing = new Set();
      while (changing.size < Math.round(stars.length * .05)) changing.add(pick(stars));
      changing.forEach(star => { star.glyph = pick(star.layer.glyphs.filter(glyph => glyph !== star.glyph)); });
    }
    // 切页时整片星空顺着方向滑一下，越近的层滑得越远
    let push = 0;
    if (rush && dt) {
      const t = (now - rush.start) / 460;
      if (t >= 1) rush = null;
      else push = rush.dir * 260 * (1 - t) ** 2;
    }
    for (const cluster of clusters) {
      const phase = dynamic() ? clamp((now - cluster.changed) / 600, 0, 1) : 1;
      cluster.tint = cluster.from + (cluster.target - cluster.from) * phase;
    }
    for (const star of stars) {
      const cluster = star.cluster, limitX = cluster ? 380 : width, limitY = cluster ? 256 : height;
      if (dt) {
        const originX = cluster ? 190 : 0, originY = cluster ? 128 : 0;
        star.x = wrap(star.x + originX - star.vx * dt, limitX) - originX;
        star.y = wrap(star.y + originY - (star.vx * star.vy + (cluster ? 0 : push * star.layer.speed / 6)) * dt, limitY) - originY;
      }
      const x = star.x + (cluster?.x || 0), y = star.y + (cluster?.y || 0);
      const dx = x - pointer.x, dy = y - pointer.y, distance = Math.hypot(dx,dy);
      const shove = distance < 120 && distance > 0 ? (1 - distance / 120) * 17 / distance : 0;
      const damping = dt ? 1 - Math.exp(-dt * 8) : 0;
      star.px += (dx * shove - star.px) * damping;
      star.py += (dy * shove - star.py) * damping;
      star.drawX = x + star.px;
      star.drawY = y + star.py;
    }
    ctx.strokeStyle = palette.base;
    for (const [a,b] of freeLinks) {
      const gap = Math.hypot(a.drawX-b.drawX,a.drawY-b.drawY);
      if (gap > 170) continue;              // 跨过屏幕边缘回绕的不连
      ctx.beginPath();
      ctx.moveTo(a.drawX,a.drawY);
      ctx.lineTo(b.drawX,b.drawY);
      ctx.globalAlpha = palette.lineAlpha * (1 - gap / 200);
      ctx.stroke();
    }
    for (const [cluster,a,b] of links) {
      if (Math.hypot(a.drawX-b.drawX,a.drawY-b.drawY) > 114) continue;
      ctx.beginPath();
      ctx.moveTo(a.drawX,a.drawY);
      ctx.lineTo(b.drawX,b.drawY);
      ctx.strokeStyle = palette.base;
      ctx.globalAlpha = palette.lineAlpha * (1 - cluster.tint);
      ctx.stroke();
      if (cluster.tint > 0) {
        ctx.strokeStyle = cluster.color;
        ctx.globalAlpha = .34 * cluster.tint;
        ctx.stroke();
      }
    }
    for (const star of stars) {
      const twinkle = (1 + Math.sin(now * Math.PI * 2 / star.period + star.phase)) / 2;
      const [low, high] = star.layer.alpha, tint = star.cluster?.tint || 0;
      const alpha = low + (high - low) * twinkle;
      if (star.layer.primary) sparkle(star, alpha);
      sprite(star.size,star.ink,star.glyph,star.drawX,star.drawY,alpha * (1 - tint));
      if (tint > 0) sprite(star.size,star.cluster.bay.key,star.glyph,star.drawX,star.drawY,.34 * tint * (.82 + .3 * twinkle));
    }
    effects = effects.filter(effect => now - effect.start < effect.duration);
    for (const effect of effects) {
      const t = clamp((now - effect.start) / effect.duration, 0, 1);
      effect.parts.forEach(({glyph, vx, vy}, index) => {
        const travel = effect.meteor ? t - index * .021 : 1 - (1 - t) ** 2;
        if (travel < 0) return;
        sprite(effect.meteor ? 13 : 12, effect.meteor ? "trail" : effect.key, glyph,
          effect.x + travel * vx, effect.y + travel * vy, (1 - t) * (1 - index / 23));
      });
    }
    ctx.globalAlpha = 1;
  }
  function stop() {
    cancelAnimationFrame(frame);
    frame = lastTick = drawnAt = 0;
  }
  function animate(now) {
    frame = 0;
    if (!allowed()) return stop();
    const gap = lastTick ? now - lastTick : 0;
    lastTick = now;
    const interval = rush ? 0 : now - activeAt < 8000 ? 1000 / 30 : 1000 / 20;
    if (!drawnAt || now - drawnAt >= interval - 1) {
      const start = performance.now();
      paint(now, drawnAt ? Math.min(.1, (now - drawnAt) / 1000) : 0);
      drawnAt = now;
      slow = gap > 28 || performance.now() - start > 28 ? slow + 1 : 0;
      if (slow >= 20) {
        slow = 0;
        throttled++;
        if (throttled === 1) seedStars();
        else {
          effects = [];
          paint(now,0);
          return stop();
        }
      }
    }
    frame = requestAnimationFrame(animate);
  }
  function sync(recolor = false) {
    paletteDirty ||= recolor;
    stop();
    canvas.hidden = mode === "off" || !ctx || !ink;
    if (canvas.hidden || !visible()) { if (ctx && ink) release(); return; }
    const ratio = backingRatio();
    const resized = width !== innerWidth || height !== innerHeight;
    if (resized || released || pixelRatio !== ratio) {
      width = innerWidth;
      height = innerHeight;
      pixelRatio = ratio;
      canvas.width = Math.round(width * pixelRatio);
      canvas.height = Math.round(height * pixelRatio);
      ctx.setTransform(canvas.width / width,0,0,canvas.height / height,0,0);
      if (resized || !stars.length) {
        geometryDirty = true;
        seedStars();
      }
      paletteDirty = true;
      released = false;
    }
    if (paletteDirty) { rebuildAtlas(); paletteDirty = false; }
    paint(performance.now(),0);
    if (allowed()) frame = requestAnimationFrame(animate);
  }
  function activity(event) {
    // 能收到真实的输入事件，说明窗口其实看得见：外壳漏报「回来了」时在这里自己恢复。
    if (hostHidden && event) { hostHidden = false; visibility(); }
    activeAt = performance.now();
    if (event?.type === "pointermove") { pointer.x = event.clientX; pointer.y = event.clientY; }
  }
  function orient() { geometryDirty = true; }
  function effect(bay, meteor) {
    if (!bay || !allowed()) return;
    const rect = bay.el.getBoundingClientRect(), cluster = clusters.find(item => item.bay === bay);
    const sign = (rect.width ? rect.left : cluster.x) > width / 2 ? -1 : 1;
    const x = rect.width ? rect.left + rect.width * (sign > 0 ? .84 : .16) : cluster.x;
    const y = rect.height ? rect.top + rect.height * .32 : cluster.y;
    const parts = Array.from({length:meteor ? 13 : 16}, () => meteor
      ? {glyph:pick(hex),vx:sign * width * .71,vy:-height * .27}
      : {glyph:pick(layers[1].glyphs),vx:random(-145,145),vy:random(-185,32)});
    effects.push({x,y,parts,meteor,key:bay.key,start:performance.now(),duration:meteor ? 900 : 500});
    activity();
  }
  function visibility() {
    if (!visible()) { effects = []; slow = 0; stop(); if (ctx && ink) release(); }
    else sync();
  }
  function bind() {
    for (const event of ["pointermove","pointerdown","keydown","wheel"]) document.addEventListener(event, activity, {passive:true});
    document.addEventListener("pointerout", event => {
      if (!event.relatedTarget) { pointer.x = -1000; pointer.y = -1000; }
    });
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("focus", activity);
    document.addEventListener("freeze", () => { suspended = true; visibility(); });
    document.addEventListener("resume", () => { suspended = false; visibility(); });
    window.addEventListener("pagehide", () => { suspended = true; visibility(); });
    window.addEventListener("pageshow", () => { suspended = false; visibility(); });
    window.addEventListener("resize", () => sync());
    window.addEventListener("scroll", orient, {passive:true});
    if (window.ResizeObserver) {
      const observer = new ResizeObserver(orient);
      for (const bay of bays) observer.observe(bay.el);
    }
    document.fonts?.load('13px "Exo 2"').then(() => sync(true), () => {});
    activity();
    sync(true);
  }
  return {
    bind, recolor:() => sync(true), geometry:orient,
    setMode(next) {
      if (!["dynamic","static","off"].includes(next) || next === mode) return;
      mode = next;
      effects = [];
      if (mode === "dynamic" && throttled) {
        throttled = slow = 0;
        if (width) seedStars();
      }
      sync();
    },
    motionChanged() { effects = []; sync(); },
    setSaver(flag) {
      flag = !!flag;
      if (saver === flag) return;
      saver = flag;
      sync();
    },
    // 桌面外壳在窗口最小化、进托盘、再回来时调用（window.orchDesk.windowHidden）。
    hostHidden(flag) {
      flag = !!flag;
      if (hostHidden === flag) return;
      hostHidden = flag;
      visibility();
    },
    updateClusters() {
      let changed = false;
      for (const cluster of clusters) {
        const target = cluster.bay.el.dataset.state === "working" ? 1 : 0;
        if (cluster.target === target) continue;
        changed = true;
        cluster.changed = performance.now();
        cluster.from = cluster.tint;
        cluster.target = target;
      }
      if (changed) {
        activity();
        if (!dynamic() && visible() && mode !== "off" && width && ctx && ink) paint(performance.now(),0);
      }
    },
    warp(dir) {
      if (!allowed()) return;
      rush = {dir, start:performance.now()};
      activity();
    },
    deliver:bay => effect(bay,true),
    shatter:bay => effect(bay,false)
  };
})();

/* ── 玻璃反光与性能 ─────────────────────────── */
let opticsRects = null, opticalInput = null, activeParallax = null, opticsFrame = 0;
let previousFrame = null, slowFrames = 0, opticalDirty = false, inputPending = false, opticsRunning = false, opticsStartedAt = 0;
let autoLite = false, orientationAllowed = false;
const canRequestTilt = typeof window.DeviceOrientationEvent?.requestPermission === "function";

function addOptics(el) {
  const optics = document.createElement("span");
  optics.className = "glass-optics";
  optics.setAttribute("aria-hidden", "true");
  optics.innerHTML = '<span class="glass-edge"></span>';
  el.append(optics);
}
function invalidateOptics() {
  opticsRects = null;
  queueOptics();
}
function queueOptics() {
  if (!opticsRunning || !opticalInput) return;
  opticalDirty = true;
  if (!opticsFrame) opticsFrame = requestAnimationFrame(drawOpticsFrame);
}
function onOpticalPointer(event) {
  if (event.pointerType === "touch") return;
  if (opticalInput?.x === event.clientX && opticalInput?.y === event.clientY) return;
  opticalInput = {x:event.clientX, y:event.clientY};
  inputPending = true;
  queueOptics();
}
function resetOpticalPointer(event) {
  if (event.relatedTarget || event.pointerType === "touch" || !opticalInput || "gx" in opticalInput) return;
  clearOpticalInput();
}
function clearOpticalInput() {
  if (opticsFrame) cancelAnimationFrame(opticsFrame);
  opticsFrame = slowFrames = 0;
  previousFrame = null;
  opticalDirty = inputPending = false;
  opticalInput = null;
  document.querySelectorAll(".glass-optics.is-lit").forEach(el => el.classList.remove("is-lit"));
  movePortrait(null);
}
function onOrientation(event) {
  if (event.beta == null || event.gamma == null) return;
  const gx = clamp(event.gamma,-25,25) / 25, gy = clamp(event.beta,-25,25) / 25;
  // Some sensors repeat readings while still. Ignore sub-pixel jitter as well.
  if (Math.abs(gx - opticalInput?.gx) < .005 && Math.abs(gy - opticalInput?.gy) < .005) return;
  opticalInput = {gx, gy};
  inputPending = true;
  queueOptics();
}
function movePortrait(bay, x, y) {
  if (activeParallax && activeParallax !== bay) {
    activeParallax.style.removeProperty("--px");
    activeParallax.style.removeProperty("--py");
  }
  activeParallax = bay;
  if (!bay) return;
  bay.style.setProperty("--px", x + "px");
  bay.style.setProperty("--py", y + "px");
}
function drawOptics() {
  if (!opticsRects) {
    const lanesRect = $("lanes").getBoundingClientRect();
    opticsRects = [...document.querySelectorAll(".glass-optics")].flatMap(el => {
      const rect = el.getBoundingClientRect();
      const lane = el.parentNode.classList.contains("lane");
      const clipped = lane && (rect.bottom <= lanesRect.top || rect.top >= lanesRect.bottom);
      const visible = rect.width && rect.height && !clipped && rect.bottom > 0 && rect.top < innerHeight;
      if (!visible) el.classList.remove("is-lit");
      return visible ? [{el, rect}] : [];
    });
  }
  const input = opticalInput;
  const tilt = input && "gx" in input;
  if (tilt) {
    document.documentElement.style.setProperty("--gx", String(input.gx));
    document.documentElement.style.setProperty("--gy", String(input.gy));
  }
  let parallax = null;
  for (const {el, rect} of opticsRects) {
    const x = tilt ? rect.width / 2 : input.x - rect.left;
    const y = tilt ? 0 : input.y - rect.top;
    el.style.setProperty("--mx", tilt ? "calc(" + x + "px + var(--gx) * " + rect.width * .43 + "px)" : x + "px");
    el.style.setProperty("--my", tilt ? "calc(" + rect.height * .16 + "px + var(--gy) * " + rect.height * .13 + "px)" : y + "px");
    el.classList.add("is-lit");
    const parent = el.parentNode;
    if (!tilt && parent.classList.contains("char-bay") &&
        x >= 0 && x <= rect.width && y >= 0 && y <= rect.height) {
      parallax = parent;
      movePortrait(parent, (x / rect.width - .5) * 6, (y / rect.height - .5) * 6);
    }
  }
  if (!parallax) movePortrait(null);
}
function drawOpticsFrame(now) {
  opticsFrame = 0;
  if (!opticsRunning || !opticalDirty) return;
  opticalDirty = false;
  if (inputPending) {
    inputPending = false;
    // 预热 3 秒。间隔达到 120ms 即中断采样，包含后台节流的 >250ms 帧。
    const gap = previousFrame === null ? 0 : now - previousFrame;
    const warmedUp = now - opticsStartedAt >= 3000;
    slowFrames = warmedUp && gap > 34 && gap < 120 ? slowFrames + 1 : 0;
    previousFrame = warmedUp ? now : null;
    if (slowFrames >= 45) {
      autoLite = true;
      syncOptics();
      return;
    }
  }
  drawOptics();
}
function syncOptics() {
  const lite = autoLite || lsGet("orch.glass") === "lite";
  document.documentElement.dataset.glass = lite ? "lite" : "full";
  document.body.toggleAttribute("data-page-hidden", document.hidden);
  const run = !document.hidden && !reduced && !lite;
  $("glass-tilt").hidden = !canRequestTilt || orientationAllowed || reduced || lite;
  if (opticsRunning === run) return;
  opticsRunning = run;
  if (run) {
    opticsStartedAt = performance.now();
    invalidateOptics();
    document.addEventListener("pointermove", onOpticalPointer, {passive:true});
    document.addEventListener("pointerout", resetOpticalPointer, {passive:true});
    if (window.DeviceOrientationEvent && (!canRequestTilt || orientationAllowed)) {
      window.addEventListener("deviceorientation", onOrientation);
    }
  } else {
    clearOpticalInput();
    document.removeEventListener("pointermove", onOpticalPointer);
    document.removeEventListener("pointerout", resetOpticalPointer);
    window.removeEventListener("deviceorientation", onOrientation);
  }
}
function bindOptics() {
  document.querySelectorAll(".topbar,.flow-wrap,.events-panel,.char-bay").forEach(addOptics);
  const sizeWatch = new ResizeObserver(invalidateOptics);
  for (const id of ["stage","flow-wrap","lanes","broadcast"]) sizeWatch.observe($(id));
  window.addEventListener("resize", invalidateOptics);
  window.addEventListener("scroll", invalidateOptics, {capture:true, passive:true});
  window.addEventListener("storage", event => { if (event.key === "orch.glass" || event.key === null) syncOptics(); });
  document.addEventListener("visibilitychange", () => {
    syncOptics();
    bays.forEach(scheduleBlink);
  });
  $("glass-tilt").onclick = async () => {
    try {
      orientationAllowed = await window.DeviceOrientationEvent.requestPermission() === "granted";
      if (orientationAllowed && opticsRunning) window.addEventListener("deviceorientation", onOrientation);
    } catch (error) {
      orientationAllowed = false;
    }
    syncOptics();
    closeMore(true);
    if (!orientationAllowed) showToast("倾斜反光未获授权，可继续用指针控制反光");
  };
  syncOptics();
}

