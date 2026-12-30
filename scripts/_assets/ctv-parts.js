/* content-to-video 零件库（可选）：window.CTVParts
 *
 * 定位：不是版式，也不是必须整套调用的框架。每个函数只做一件事——把「某个元素 +
 * 一段时间区间」挂到调用方的主时间轴 `tl` 上，并返回它创建/操作的 DOM 引用。
 * 可以只取其中两三个，也可以完全不用、直接写 GSAP / Canvas / WebGL。
 *
 * 承重约定（为了让渲染器逐帧 seek 出来的就是你看到的帧）：
 * 1. 所有状态变化都挂在传入的 paused 主时间轴 `tl` 上；不自己创建独立 ticker，
 *    不读 Date.now()/performance.now()，不用 Math.random()。
 * 2. 补间一律 fromTo + immediateRender:true：入场/显隐初态在构建时即写入并纳入 GSAP
 *    缓存。渲染器直接 seek 到 at 之前（或先跳后段再回前段）都拿到一致的 from 态，
 *    不会出现「补间未开始先露全亮、到点突然闪隐」。代价是同一属性别叠多条补间。
 * 3. 文字拆片只在初次构建时做一次；之后所有帧都是改 opacity/transform/color/
 *    textContent 的纯函数，不在补间回调里量 DOM 几何。
 */
(function (global) {
  "use strict";

  var VERSION = "1.0.0";

  function resolveEl(target, mountParent) {
    if (!target) return null;
    if (typeof target !== "string") return target;
    var el = document.querySelector(target);
    if (!el && mountParent && typeof mountParent === "object") return mountParent;
    return el;
  }

  function requireTarget(target, label) {
    var el = resolveEl(target);
    if (!el) throw new Error("CTVParts." + label + ": 找不到目标元素 " + String(target));
    return el;
  }

  function sentenceList(timing) {
    var t = timing || global.__TIMING__ || {};
    var out = [];
    (t.segments || []).forEach(function (sg) {
      (sg.sentences || []).forEach(function (s) {
        var st = Number(s.start_time) || 0;
        var dur = Math.max(0.05, Number(s.duration) || 0.1);
        out.push({
          text: String(s.text || ""),
          start_time: st,
          duration: dur,
          end: st + dur,
          speaker: s.speaker || "",
          segId: sg.id || "",
          segTitle: sg.title || ""
        });
      });
    });
    return out.sort(function (a, b) { return a.start_time - b.start_time; });
  }

  // 把一句话按字符包成 <span>（保留原空格与标点，inline 排列自然换行）
  function splitChars(el, text) {
    var txt = text != null ? String(text) : (el.textContent || "");
    el.textContent = "";
    var spans = [];
    for (var i = 0; i < txt.length; i++) {
      var sp = document.createElement("span");
      sp.textContent = txt[i];
      sp.style.display = "inline";
      el.appendChild(sp);
      spans.push(sp);
    }
    return spans;
  }

  /* 1. 逐字揭示：标题、金句、结论句的默认好用手感。
   * opts: {at, duration=0.45, stagger=0.025, y=18, scale=1, opacityFrom=0, ease="power2.out"} */
  function revealChars(tl, target, opts) {
    var el = requireTarget(target, "revealChars");
    var o = opts || {};
    var at = Number(o.at) || 0;
    var spans = splitChars(el, o.text);
    tl.fromTo(spans,
      { autoAlpha: o.opacityFrom == null ? 0 : o.opacityFrom, y: o.y == null ? 18 : o.y,
        scale: o.scale == null ? 1 : o.scale },
      { autoAlpha: 1, y: 0, scale: 1, duration: o.duration == null ? 0.45 : o.duration,
        stagger: o.stagger == null ? 0.025 : o.stagger, ease: o.ease || "power2.out",
        immediateRender: true },
      at);
    return spans;
  }

  /* 2. 打字机：代理对象数值补间，onUpdate 只写 textContent（不量 DOM）。
   * opts: {at, duration, text, cursor=false, cursorChar="▍", ease="none"} */
  function typewriter(tl, target, opts) {
    var el = requireTarget(target, "typewriter");
    var o = opts || {};
    var at = Number(o.at) || 0;
    var txt = o.text != null ? String(o.text) : (el.textContent || "");
    var dur = o.duration == null ? Math.max(0.6, txt.length * 0.045) : o.duration;
    var useCursor = !!o.cursor;
    var cursorChar = o.cursorChar || "▍";
    var state = { n: 0 };
    function render() {
      var n = Math.max(0, Math.min(txt.length, Math.round(state.n)));
      el.textContent = txt.slice(0, n) + (useCursor && n < txt.length ? cursorChar : "");
    }
    el.textContent = "";
    tl.fromTo(state, { n: 0 }, {
      n: txt.length, duration: Math.max(0.05, dur), ease: o.ease || "none",
      immediateRender: true, onUpdate: render
    }, at);
    return el;
  }

  /* 3. 数字滚动：数值补间，单位/前后缀独立拼接不丢字；支持千分位与小数位数。
   * 目标元素请放数值本身（单位可传 opts.unit 或写 data-unit）。
   * opts: {at, duration=1.2, from=0, to(必填或 data-to), decimals, prefix="", unit, comma=true, ease="power2.out"} */
  function count(tl, target, opts) {
    var el = requireTarget(target, "count");
    var o = opts || {};
    var at = Number(o.at) || 0;
    var toRaw = o.to != null ? o.to : el.getAttribute("data-to");
    var to = Number(toRaw);
    if (!isFinite(to)) throw new Error("CTVParts.count: 需要有限数值 to 或 data-to");
    var from = o.from != null ? Number(o.from) : 0;
    var decimals = o.decimals != null ? Number(o.decimals)
      : (String(toRaw).indexOf(".") >= 0 ? String(toRaw).split(".")[1].length : 0);
    var comma = o.comma !== false;
    var prefix = o.prefix != null ? String(o.prefix) : (el.getAttribute("data-prefix") || "");
    var unit = o.unit != null ? String(o.unit) : (el.getAttribute("data-unit") || "");
    var state = { v: from };
    function fmt(v) {
      var fixed = v.toFixed(Math.max(0, decimals));
      if (comma) {
        var parts = fixed.split(".");
        parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ",");
        fixed = parts.join(".");
      }
      return prefix + fixed + unit;
    }
    function render() { el.textContent = fmt(state.v); }
    render();
    tl.fromTo(state, { v: from }, {
      v: to, duration: o.duration == null ? 1.2 : o.duration,
      ease: o.ease || "power2.out", immediateRender: true, onUpdate: render
    }, at);
    return el;
  }

  /* 4. SVG 描边：原生 stroke-dasharray / dashoffset，无需 DrawSVG 付费插件。
   * 在构建期一次性量 getTotalLength()，渲染期只补间 dashoffset（len→0 为画入）。
   * from 是起始完成度（默认 0 完全未画），画入到 1；reverse:true 反向从 from 收线到 0。
   * opts: {at, duration=1.2, stagger=0, ease="power1.inOut", from=0, reverse=false} */
  function draw(tl, target, opts) {
    var nodes = typeof target === "string" ? document.querySelectorAll(target)
      : (target && typeof target.length === "number" && !target.tagName ? target : [target]);
    var list = Array.prototype.slice.call(nodes || []);
    var o = opts || {};
    var at = Number(o.at) || 0;
    var pFrom = o.from != null ? Number(o.from) : 0;
    var pTo = o.reverse ? 0 : 1;
    list.forEach(function (el, i) {
      if (!el || typeof el.getTotalLength !== "function") return;
      var len = el.getTotalLength();
      if (!len) return;
      var dashFrom = len * (1 - pFrom);
      var dashTo = len * (1 - pTo);
      el.style.strokeDasharray = String(len);
      el.style.strokeDashoffset = String(dashFrom);
      tl.fromTo(el, { strokeDashoffset: dashFrom },
        { strokeDashoffset: dashTo, duration: o.duration == null ? 1.2 : o.duration,
          ease: o.ease || "power1.inOut", immediateRender: true },
        at + i * (o.stagger || 0));
    });
    return list;
  }

  /* 5. 转场擦除：clip-path 同族插值，不会跳变。
   * opts: {at, duration=0.6, direction="left"|"right"|"up"|"down"|"circle",
   *        origin="50% 50%", exit=false, ease="power3.inOut"} */
  function wipe(tl, target, opts) {
    var el = requireTarget(target, "wipe");
    var o = opts || {};
    var at = Number(o.at) || 0;
    var dir = o.direction || "left";
    var hideMap = {
      left: "inset(0% 100% 0% 0%)",
      right: "inset(0% 0% 0% 100%)",
      up: "inset(100% 0% 0% 0%)",
      down: "inset(0% 0% 100% 0%)"
    };
    var showMap = {
      left: "inset(0% 0% 0% 0%)",
      right: "inset(0% 0% 0% 0%)",
      up: "inset(0% 0% 0% 0%)",
      down: "inset(0% 0% 0% 0%)"
    };
    var fromClip, toClip;
    if (dir === "circle") {
      var org = o.origin || "50% 50%";
      fromClip = "circle(0% at " + org + ")";
      toClip = "circle(78% at " + org + ")";
    } else {
      fromClip = hideMap[dir] || hideMap.left;
      toClip = showMap[dir] || showMap.left;
    }
    var f = o.exit ? toClip : fromClip;
    var t = o.exit ? fromClip : toClip;
    var tweenVars = {
      clipPath: t, duration: o.duration == null ? 0.6 : o.duration,
      ease: o.ease || "power3.inOut", immediateRender: true
    };
    if (o.exit) {
      tl.fromTo(el, { clipPath: f, autoAlpha: 1 }, {
        clipPath: t, autoAlpha: 0, duration: tweenVars.duration,
        ease: tweenVars.ease, immediateRender: true
      }, at);
    } else {
      tl.fromTo(el, { clipPath: f, autoAlpha: 1 }, tweenVars, at);
    }
    return el;
  }

  /* 6. 通用入场预设（不规定你在哪用，只给一组稳的物理手感）：
   * preset: "fade" | "rise" | "left" | "right" | "pop" | "zoom" */
  function enter(tl, target, opts) {
    var el = requireTarget(target, "enter");
    var o = opts || {};
    var at = Number(o.at) || 0;
    var preset = o.preset || "rise";
    var dist = o.distance == null ? 32 : o.distance;
    var fromMap = {
      fade: { autoAlpha: 0 },
      rise: { autoAlpha: 0, y: dist },
      left: { autoAlpha: 0, x: -dist },
      right: { autoAlpha: 0, x: dist },
      pop: { autoAlpha: 0, scale: 0.86 },
      zoom: { autoAlpha: 0, scale: 1.08 }
    };
    var toMap = { autoAlpha: 1, x: 0, y: 0, scale: 1 };
    tl.fromTo(el, fromMap[preset] || fromMap.rise, {
      autoAlpha: toMap.autoAlpha, x: toMap.x, y: toMap.y, scale: toMap.scale,
      duration: o.duration == null ? 0.55 : o.duration,
      ease: o.ease || "power3.out", immediateRender: true
    }, at);
    return el;
  }

  /* 7. 字幕轨：读 __TIMING__ 的逐句时间轴，一个挂载容器内逐句切换。
   * mode: "clean"（整句淡入淡出）| "karaoke"（逐字点亮到 accent 色）| "type"（逐字出现）
   * opts: {atOffset=0, mode="clean", speaker=true, color, activeColor, fontSize,
   *        bottom, className, sentences} —— 返回每句的外层元素数组。
   * 若 mount 选择器不存在，自动在 #root 底部创建一个绝对定位字幕层。 */
  function subtitle(tl, mount, opts) {
    var o = opts || {};
    var host = typeof mount === "string" ? document.querySelector(mount) : mount;
    if (!host) {
      host = document.createElement("div");
      host.className = "ctv-subtitle";
      (document.getElementById("stage") || document.getElementById("root") || document.body).appendChild(host);
    }
    host.style.position = host.style.position || "relative";
    if (o.bottom != null) {
      host.style.position = "absolute";
      host.style.left = "64px";
      host.style.right = "64px";
      host.style.bottom = o.bottom + "px";
    }
    if (o.fontSize) host.style.fontSize = typeof o.fontSize === "number" ? o.fontSize + "px" : o.fontSize;
    var list = o.sentences || sentenceList();
    var made = [];
    var mode = o.mode || "clean";
    var baseColor = o.color || "rgba(241,245,249,0.42)";
    var hiColor = o.activeColor || "#f8fafc";

    list.forEach(function (s, idx) {
      var start = s.start_time + (o.atOffset || 0);
      var dur = Math.max(0.08, s.duration);
      var row = document.createElement("div");
      row.className = "ctv-sub-row" + (o.className ? " " + o.className : "");
      row.style.position = "absolute";
      row.style.left = "0";
      row.style.right = "0";
      row.style.bottom = "0";
      row.style.visibility = "hidden";
      row.style.opacity = "0";
      if (o.speaker !== false && s.speaker) {
        var tag = document.createElement("span");
        tag.className = "ctv-speaker";
        tag.textContent = s.speaker + "  ";
        tag.style.marginRight = "12px";
        tag.style.fontWeight = "700";
        row.appendChild(tag);
      }
      var body = document.createElement("span");
      row.appendChild(body);
      host.appendChild(row);
      made.push(row);

      // 每句只用一个 fromTo(keyframes) 管外层可见性包络：单补间无属性重叠，
      // 渲染器直接 seek 到任意帧（含先跳后句再回前句）都还原同一状态。
      var fi = Math.min(0.2, dur * 0.2);
      var fo = Math.min(0.16, dur * 0.2);
      var hold = Math.max(0.01, dur - fi - fo);
      tl.fromTo(row, { autoAlpha: 0 }, {
        keyframes: [
          { autoAlpha: 1, duration: fi, ease: "none" },
          { autoAlpha: 1, duration: hold },
          { autoAlpha: 0, duration: fo, ease: "none" }
        ],
        immediateRender: true
      }, start);

      if (mode === "clean") {
        tl.fromTo(body, { y: 8 }, { y: 0, duration: Math.min(0.3, dur * 0.25),
          ease: "power2.out", immediateRender: true }, start);
      } else {
        var spans = splitChars(body, s.text);
        var lead = s.text.length > 0 ? Math.min(0.6, dur * 0.2) : 0;
        var speakDur = Math.max(0.1, dur - lead * 0.5);
        if (mode === "karaoke") {
          var perChar = Math.min(0.14, speakDur / Math.max(1, spans.length));
          var step = Math.max(0, (speakDur - perChar) / Math.max(1, spans.length));
          tl.fromTo(spans, { color: baseColor }, { color: hiColor, duration: perChar,
            stagger: step, ease: "none", immediateRender: true }, start + lead * 0.4);
        } else { // type
          var per = Math.min(0.08, (speakDur * 0.75) / Math.max(1, spans.length));
          tl.fromTo(spans, { autoAlpha: 0 }, { autoAlpha: 1, duration: 0.02, stagger: per,
            ease: "none", immediateRender: true }, start);
        }
      }
    });
    return made;
  }

  global.CTVParts = {
    version: VERSION,
    sentences: sentenceList,
    splitChars: splitChars,
    revealChars: revealChars,
    typewriter: typewriter,
    count: count,
    draw: draw,
    wipe: wipe,
    enter: enter,
    subtitle: subtitle
  };
})(typeof window !== "undefined" ? window : globalThis);
