(function () {
  "use strict";

  function copyText(text) {
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.top = "-1000px";
      area.style.opacity = "0";
      document.body.appendChild(area);
      var active = document.activeElement;
      area.select();
      var ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (e) {
        ok = false;
      }
      document.body.removeChild(area);
      if (active && typeof active.focus === "function") active.focus();
      if (ok) resolve();
      else reject(new DOMException("复制失败", "NotAllowedError"));
    });
  }

  // 非安全上下文（http://局域网IP）下浏览器不提供 ClipboardItem，clipboard 要么没有、要么调用必然被拒，
  // 而 Mintlify 的"复制本页"会先 new ClipboardItem 再 clipboard.write，因此两者都要补上。
  if (!window.isSecureContext) {
    if (typeof window.ClipboardItem !== "function") {
      window.ClipboardItem = function ClipboardItem(items) {
        var data = items || {};
        this.types = Object.keys(data);
        this.getType = function (type) {
          if (!(type in data)) return Promise.reject(new DOMException("没有该类型", "NotFoundError"));
          return Promise.resolve(data[type]);
        };
      };
    }
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        writeText: function (text) {
          return copyText(String(text));
        },
        write: function (items) {
          var item = items && items[0];
          if (!item || typeof item.getType !== "function") {
            return Promise.reject(new DOMException("复制失败", "NotAllowedError"));
          }
          return Promise.resolve(item.getType("text/plain"))
            .then(function (blob) {
              return typeof blob === "string" ? blob : blob.text();
            })
            .then(copyText);
        },
      },
    });
  }

  if (!document.getElementById("sundocs-widget-script")) {
    var script = document.createElement("script");
    script.id = "sundocs-widget-script";
    script.src = "/sun/static/widget/sun-widget.js";
    script.defer = true;
    (document.head || document.documentElement).appendChild(script);
  }

  // 右侧目录收起按钮。布局在 sun-style.css；没有 :has() 时不启用，避免目录藏了正文却没有变宽。
  if (!(window.CSS && CSS.supports("selector(:has(*))"))) return;

  var TOC_KEY = "docs-toc-collapsed";
  var TOC_CLASS = "toc-collapsed";
  var TOC_HIDE = "Hide table of contents";
  var TOC_SHOW = "Show table of contents";

  function tocCollapsed() {
    return document.documentElement.classList.contains(TOC_CLASS);
  }

  function setTocCollapsed(collapsed) {
    document.documentElement.classList.toggle(TOC_CLASS, collapsed);
    try {
      if (collapsed) localStorage.setItem(TOC_KEY, "1");
      else localStorage.removeItem(TOC_KEY);
    } catch (e) {
      // 存储不可用时只在本页生效
    }
  }

  try {
    if (localStorage.getItem(TOC_KEY) === "1") setTocCollapsed(true);
  } catch (e) {
    // 忽略
  }

  function renderTocButton(btn) {
    var collapsed = tocCollapsed();
    var label = collapsed ? TOC_SHOW : TOC_HIDE;
    btn.setAttribute("aria-expanded", String(!collapsed));
    btn.setAttribute("aria-label", label);
    btn.title = label;
  }

  function startTocButton() {
    if (document.getElementById("toc-collapse-toggle")) return;
    var btn = document.createElement("button");
    btn.id = "toc-collapse-toggle";
    btn.type = "button";
    btn.setAttribute("aria-controls", "table-of-contents-layout");

    function icon(className, d) {
      var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("viewBox", "0 0 24 24");
      svg.setAttribute("aria-hidden", "true");
      svg.setAttribute("class", className);
      var path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", d);
      svg.appendChild(path);
      return svg;
    }
    btn.appendChild(icon("toc-chevron", "M9 18l6-6-6-6"));
    btn.appendChild(icon("toc-glyph", "M4 6h16M4 12h10M4 18h16"));

    btn.addEventListener("click", function () {
      setTocCollapsed(!tocCollapsed());
      renderTocButton(btn);
    });

    function syncToc() {
      var stored = false;
      try {
        stored = localStorage.getItem(TOC_KEY) === "1";
      } catch (e) {
        stored = false;
      }
      setTocCollapsed(stored);
      renderTocButton(btn);
    }
    window.addEventListener("storage", function (event) {
      if (event.storageArea !== localStorage) return;
      if (event.key === null || event.key === TOC_KEY) syncToc();
    });
    window.addEventListener("pageshow", syncToc);
    renderTocButton(btn);
    document.body.prepend(btn);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", startTocButton, { once: true });
  else startTocButton();
})();
