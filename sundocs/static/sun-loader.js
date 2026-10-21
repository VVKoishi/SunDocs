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
})();
