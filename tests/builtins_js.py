"""粗查没有定义过的函数调用：够拦住漏搬、改名没改全，不求完整解析 JS。"""
import re

KNOWN = set("""if for while switch catch return typeof function await async of in new else do void super
parseInt parseFloat isNaN isFinite String Number Boolean Array Object Map Set WeakMap Date Promise Symbol RegExp Error
TypeError Math JSON fetch setTimeout clearTimeout setInterval clearInterval requestAnimationFrame cancelAnimationFrame
requestIdleCallback queueMicrotask matchMedia getComputedStyle encodeURIComponent decodeURIComponent structuredClone
addEventListener ResizeObserver MutationObserver IntersectionObserver AbortController Image URL Blob FileReader
confirm alert Path2D CustomEvent Event Uint8Array Float32Array BigInt createImageBitmap OffscreenCanvas URLSearchParams""".split())


def undefined_calls(source):
    code = re.sub(r"/\*.*?\*/", " ", source, flags=re.S)
    code = re.sub(r"(^|[\s;{}(,])//[^\n]*", r"\1", code)
    code = re.sub(r"([=(,:]\s*)/(?![/*])(?:\\.|\[[^\]\n]*\]|[^/\\\n])+/[a-z]*", r"\1 0", code)   # 正则字面量
    code = re.sub(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', '""', code)
    calls = set(re.findall(r"(?<![\w$.#])([A-Za-z_$][\w$]*)\(", code)) - KNOWN
    missing = []
    for name in sorted(calls):
        n = re.escape(name)
        declared = (rf"(?:function\*?|const|let|var|class)\s+{n}(?![\w$])"          # 声明
                    rf"|(?<![\w$.]){n}\s*(?:=(?!=)|=>)"                              # 赋值、箭头参数
                    rf"|(?:const|let|var)\s*[{{\[][^=]*(?<![\w$]){n}(?![\w$])[^=]*="  # 解构
                    rf"|\([^()]*(?<![\w$.]){n}(?![\w$(])[^()]*\)\s*(?:=>|\{{)"       # 形参
                    rf"|(?m:^\s*(?:async\s+|get\s+|static\s+)*{n}\([^()]*\)\s*\{{)")  # 方法
        if not re.search(declared, code):
            missing.append(name)
    return missing
