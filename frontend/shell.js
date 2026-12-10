(function () {
  var THEME_KEY = "nh_theme";

  // 故障类型中文名，支持 link_down+host_unreachable 这种复合值
  var FAULT_LABELS = {
    link_down: "链路断开",
    link_up: "链路恢复",
    host_unreachable: "主机不可达",
    host_up: "主机恢复",
    flow_error: "流表错误",
    normal: "正常",
    unknown: "未知"
  };
  window.nhFaultLabel = function (value) {
    if (!value) return "-";
    return String(value).split("+").map(function (part) {
      var key = part.trim();
      return FAULT_LABELS[key] || key;
    }).filter(function (text) { return text; }).join("、");
  };
  var SUN_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>';
  var MOON_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79Z"/></svg>';
  var LOGOUT_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>';

  function getTheme() {
    try { return localStorage.getItem(THEME_KEY) === "dark" ? "dark" : "light"; } catch (e) { return "light"; }
  }
  function applyTheme(theme, animate) {
    var dark = theme === "dark";
    if (animate) {
      document.documentElement.classList.add("theme-switching");
      clearTimeout(applyTheme._t);
      applyTheme._t = setTimeout(function () {
        document.documentElement.classList.remove("theme-switching");
      }, 320);
    }
    if (dark) document.documentElement.setAttribute("data-theme", "dark");
    else document.documentElement.removeAttribute("data-theme");
    try { localStorage.setItem(THEME_KEY, dark ? "dark" : "light"); } catch (e) {}
    var btn = document.getElementById("nhThemeToggle");
    if (btn) {
      if (btn.classList.contains("auth-theme-btn")) {
        btn.innerHTML = (dark ? SUN_ICON + "浅色模式" : MOON_ICON + "深色模式");
      } else {
        btn.innerHTML = '<span class="theme-toggle-left">' + (dark ? SUN_ICON + "切换浅色" : MOON_ICON + "切换深色") +
          '</span><span class="theme-pill">' + (dark ? "深色" : "浅色") + "</span>";
      }
    }
  }
  applyTheme(getTheme(), false);

  if (!document.querySelector('link[rel="icon"]')) {
    var fav = document.createElement("link");
    fav.rel = "icon";
    fav.type = "image/png";
    fav.href = "/logo.png";
    document.head.appendChild(fav);
  }

  var path = location.pathname.replace(/\/+$/, "") || "/";
  if (path === "/login") {
    document.body.classList.add("auth-page");
    var authBtn = document.createElement("button");
    authBtn.type = "button";
    authBtn.id = "nhThemeToggle";
    authBtn.className = "auth-theme-btn";
    authBtn.onclick = function () { applyTheme(getTheme() === "dark" ? "light" : "dark", true); };
    document.body.appendChild(authBtn);
    applyTheme(getTheme(), false);
    document.documentElement.classList.remove("nh-boot");
    return;
  }

  var meta = {
    "/": ["故障分析", "注入故障、采集证据、查看模型结论与建议"],
    "/history": ["历史故障", "回看历次故障事件、证据快照、多版本分析与导出"],
    "/topology": ["拓扑管理", "查看与编辑交换机、主机和链路"],
    "/logs": ["原始日志", "Ryu 输出与结构化事件，只读"],
    "/ryu": ["Ryu 拓扑", "控制器视角的实时拓扑视图（8080 端口）"],
    "/guide": ["使用文档", "快速上手指南、三类故障演练与常见问题"],
    "/deploy": ["部署步骤", "Ubuntu 环境要求、端口规划、一键启停与评测"],
    "/about": ["关于 NetHelper", "系统架构、核心设计理念与运行信息"],
    "/account": ["个人中心", "账号信息与密码管理"],
    "/admin": ["管理", "用户账号与全站反馈"]
  }[path] || ["NetHelper", ""];

  var icons = {
    analysis: '<svg viewBox="0 0 16 16" aria-hidden="true"><polyline points="1.5 8 4.5 8 6.5 4 9.5 12 11.5 8 14.5 8"/></svg>',
    history: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.8"/><polyline points="8 4.6 8 8 10.6 9.5"/></svg>',
    topology: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="3" r="1.6"/><circle cx="3" cy="13" r="1.6"/><circle cx="13" cy="13" r="1.6"/><path d="M8 4.6 3.9 11.6M8 4.6l4.1 7M4.6 13h6.8"/></svg>',
    logs: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="1.5" y="2.5" width="13" height="11" rx="2"/><path d="M4 6.5 6.5 9 4 11.5M8.5 11.5H12"/></svg>',
    ryu: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="2.2"/><circle cx="3" cy="4" r="1.3"/><circle cx="13" cy="4" r="1.3"/><circle cx="3" cy="12" r="1.3"/><circle cx="13" cy="12" r="1.3"/><path d="M4.2 4.8 6.3 6.5M11.8 4.8 9.7 6.5M4.2 11.2 6.3 9.5M11.8 11.2 9.7 9.5"/></svg>',
    guide: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 2.5h7.5L13 5v8.5H3V2.5Z"/><path d="M5.5 7h5M5.5 9.8h5M5.5 12h3"/></svg>',
    deploy: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="2.5" width="12" height="4.5" rx="1.2"/><rect x="2" y="9" width="12" height="4.5" rx="1.2"/><circle cx="4.5" cy="4.75" r=".7"/><circle cx="4.5" cy="11.25" r=".7"/></svg>',
    about: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.8"/><path d="M8 7.2v3.6M8 5.2h.01"/></svg>',
    account: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="5.5" r="2.6"/><path d="M3 13.5c.8-2.6 2.5-3.9 5-3.9s4.2 1.3 5 3.9"/></svg>',
    admin: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.2 13.2 4v4.1c0 2.9-2.1 5-5.2 5.9-3.1-.9-5.2-3-5.2-5.9V4L8 2.2Z"/><path d="M6.2 8.3 7.6 9.7 10 7.2"/></svg>'
  };

  var opsItems = [
    { href: "/topology", label: "拓扑管理", icon: icons.topology },
    { href: "/", label: "故障分析", icon: icons.analysis },
    { href: "/history", label: "历史故障", icon: icons.history }
  ];
  var obsItems = [
    { href: "/logs", label: "原始日志", icon: icons.logs }
  ];
  var docItems = [
    { href: "/about", label: "关于 NetHelper", icon: icons.about, aboutNav: true }
  ];

  function navItem(item) {
    var active = (path === item.href) || (item.href !== "/" && path.indexOf(item.href) === 0);
    var badgeHtml = item.badgeId ? '<span class="nav-badge hidden" id="' + item.badgeId + '">0</span>' : "";
    return '<a class="nav-item' + (active ? " active" : "") + '" href="' + item.href + '">' +
      item.icon + '<span class="nav-text">' + item.label + "</span>" + badgeHtml + "</a>";
  }

  var cachedRole = "";
  var cachedUser = null;
  try {
    cachedRole = sessionStorage.getItem("nh_role") || "";
    var rawUser = sessionStorage.getItem("nh_user");
    if (rawUser) cachedUser = JSON.parse(rawUser);
  } catch (e) {}

  function ensureAdminNav(isAdmin) {
    var holder = document.querySelector("[data-bottom-nav]") || document.querySelector(".side-nav");
    if (!holder) return;
    var existing = holder.querySelector("[data-admin-nav]");
    if (isAdmin && !existing) {
      var link = document.createElement("a");
      link.className = "nav-item" + (path === "/admin" ? " active" : "");
      link.href = "/admin";
      link.setAttribute("data-admin-nav", "1");
      link.innerHTML = icons.admin + '<span class="nav-text">管理</span>';
      holder.insertBefore(link, holder.firstChild);
    } else if (!isAdmin && existing) {
      existing.remove();
    }
  }

  var sidebar = document.createElement("aside");
  sidebar.className = "sidebar";
  sidebar.innerHTML =
    '<div class="brand"><span class="brand-mark"><img src="/logo.png" alt="NetHelper"></span><div><strong>NetHelper</strong><small>基于仿真环境的 SDN 故障诊断与验证系统</small></div></div>' +
    '<nav class="side-nav" aria-label="主导航">' +
      '<p class="nav-label">网络运维</p>' + opsItems.map(navItem).join("") +
      '<p class="nav-label">观测与日志</p>' + obsItems.map(navItem).join("") +
    "</nav>" +
    '<div class="side-bottom">' +
      '<div class="side-bottom-nav" data-bottom-nav="1">' +
        (cachedRole === "admin"
          ? '<a class="nav-item' + (path === "/admin" ? " active" : "") + '" href="/admin" data-admin-nav="1">' + icons.admin + '<span class="nav-text">管理</span></a>'
          : "") +
        navItem({ href: "/account", label: "个人中心", icon: icons.account }) +
        docItems.map(navItem).join("") +
      "</div>" +
      '<button type="button" id="nhThemeToggle" class="theme-toggle"></button>' +
    "</div>";

  var healthInline =
    '<span class="health-inline" id="nhHealthCard" role="status" aria-label="底层服务状态">' +
      '<i class="side-dot" id="nhSrvRyuDot"></i><span class="health-label">Ryu</span><strong id="nhSrvRyuVal">-</strong>' +
      '<span class="health-sep">·</span>' +
      '<i class="side-dot" id="nhSrvMnDot"></i><span class="health-label">Mininet</span><strong id="nhSrvMnVal">-</strong>' +
      '<span class="health-sep">·</span>' +
      '<i class="side-dot" id="nhSrvAiDot"></i><span class="health-label">AI</span><strong id="nhSrvAiVal">-</strong>' +
      '<span class="health-sep">·</span>' +
      '<i class="side-dot" id="nhSrvBackendDot"></i><span class="health-label">后端</span><strong id="nhSrvBackendVal">-</strong>' +
      '<span id="nhHealthSummary" class="side-health-tag">检测中</span>' +
    "</span>";

  var body = document.body;
  var topbar = body.querySelector("header.topbar");
  var badges = topbar ? topbar.querySelector(".badges") : null;
  if (topbar && topbar.parentNode) topbar.parentNode.removeChild(topbar);

  var main = document.createElement("div");
  main.className = "main";

  var head = document.createElement("div");
  head.className = "page-head";
  head.innerHTML = "<div><h1>" + meta[0] + "</h1><p>" + meta[1] + "</p></div><div class=\"badges\"></div>";
  if (badges) {
    var target = head.querySelector(".badges");
    while (badges.firstChild) target.appendChild(badges.firstChild);
  }
  var badgeBox = head.querySelector(".badges");
  if (badgeBox) badgeBox.insertAdjacentHTML("afterbegin", healthInline);
  main.appendChild(head);

  Array.prototype.slice.call(body.children).forEach(function (el) {
    if (el.tagName === "SCRIPT") return;
    // .busy 是固定定位的全屏浮层，必须留在 body 下；
    // 放进 .main 后会被它的 transform 动画变成相对容器定位，滚动就跟着跑。
    if (el.id === "busy" || (el.classList && el.classList.contains("busy"))) return;
    if (el.id === "toast") return;
    main.appendChild(el);
  });

  var app = document.createElement("div");
  app.className = "app";
  app.appendChild(sidebar);
  app.appendChild(main);
  body.appendChild(app);

  var toggleBtn = document.getElementById("nhThemeToggle");
  if (toggleBtn) {
    toggleBtn.onclick = function () { applyTheme(getTheme() === "dark" ? "light" : "dark", true); };
    applyTheme(getTheme(), false);
  }

  function smoothNavigate(href) {
    var targetUrl = new URL(href, location.href);
    var targetPath = targetUrl.pathname.replace(/\/+$/, "") || "/";
    if (targetPath === path && targetUrl.search === location.search) return;
    main.classList.add("is-leaving");
    setTimeout(function () { location.href = targetUrl.href; }, 110);
  }
  window.__nhNavigate = smoothNavigate;

  function confirmLogout() {
    if (document.getElementById("nhLogoutMask")) return;
    var mask = document.createElement("div");
    mask.id = "nhLogoutMask";
    mask.className = "modal-mask";
    mask.innerHTML =
      '<div class="modal-card nh-confirm-card" role="dialog" aria-modal="true" aria-labelledby="nhLogoutTitle">' +
        '<p id="nhLogoutTitle">确定退出登录？</p>' +
        "<small>退出后将返回登录页，你保存的拓扑与故障现场不会丢失，下次登录可自动恢复。</small>" +
        '<div class="modal-actions">' +
          '<button type="button" class="btn ghost sm" data-cancel>取消</button>' +
          '<button type="button" class="btn danger sm" data-confirm>退出登录</button>' +
        "</div>" +
      "</div>";
    function close() {
      document.removeEventListener("keydown", onKey);
      mask.remove();
    }
    function onKey(e) {
      if (e.key === "Escape") close();
    }
    document.addEventListener("keydown", onKey);
    mask.onclick = function (e) { if (e.target === mask) close(); };
    mask.querySelector("[data-cancel]").onclick = close;
    var okBtn = mask.querySelector("[data-confirm]");
    okBtn.onclick = function () {
      okBtn.disabled = true;
      okBtn.textContent = "正在退出…";
      try {
        sessionStorage.removeItem("nh_role");
        sessionStorage.removeItem("nh_user");
      } catch (e) {}
      fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" })
        .catch(function () {})
        .finally(function () { location.href = "/login"; });
    };
    document.body.appendChild(mask);
    okBtn.focus();
  }
  window.__nhConfirmLogout = confirmLogout;

  /* 侧边栏点击切页流畅过渡 */
  var navEl = sidebar.querySelector(".side-nav");
  if (navEl) {
    navEl.addEventListener("click", function (event) {
      var link = event.target.closest("a.nav-item");
      if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      var targetUrl = new URL(link.href, location.href);
      var targetPath = targetUrl.pathname.replace(/\/+$/, "") || "/";
      if (targetPath === path) {
        event.preventDefault();
        return;
      }
      event.preventDefault();
      navEl.querySelectorAll("a.nav-item.active").forEach(function (a) { a.classList.remove("active"); });
      link.classList.add("active");
      main.classList.add("is-leaving");
      setTimeout(function () { location.href = link.href; }, 110);
    });
  }
  window.addEventListener("pageshow", function () {
    main.classList.remove("is-leaving");
  });

  document.addEventListener("click", function (event) {
    ["msg", "toast"].forEach(function (id) {
      var el = document.getElementById(id);
      if (el && el.classList.contains("show") && !el.contains(event.target)) {
        el.classList.remove("show");
      }
    });
  }, true);

  function setDot(id, tone) {
    var el = document.getElementById(id);
    if (el) el.className = "side-dot side-dot-" + tone;
  }
  function setText(id, text) {
    var el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  function refreshSidebarStatus() {
    if (document.hidden) return;
    fetch("/api/health/details", { credentials: "same-origin" })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (!data || !data.services) return;
        var s = data.services;
        var ryu = s.ryu || {};
        var mn = s.mininet || {};
        var llm = s.llm || {};
        var dpCount = Array.isArray(ryu.datapaths) ? ryu.datapaths.length : 0;

        setDot("nhSrvRyuDot", ryu.ok ? "ok" : "err");
        setText("nhSrvRyuVal", ryu.ok ? (dpCount + " 台交换机") : "未就绪");

        setDot("nhSrvMnDot", mn.ok ? "ok" : "err");
        setText("nhSrvMnVal", mn.ok ? "运行中" : "离线");

        setDot("nhSrvAiDot", llm.configured ? "ok" : "warn");
        setText("nhSrvAiVal", llm.configured ? (llm.model || "DeepSeek") : "规则降级");

        // 能拿到这份健康数据本身就说明后端在正常响应
        setDot("nhSrvBackendDot", "ok");
        setText("nhSrvBackendVal", "正常");

        var summary = document.getElementById("nhHealthSummary");
        if (summary) {
          summary.textContent = data.ok ? "全部正常" : "部分异常";
          summary.className = "side-health-tag " + (data.ok ? "ok" : "warn");
        }
      })
      .catch(function () {
        setDot("nhSrvRyuDot", "err");
        setDot("nhSrvMnDot", "err");
        setDot("nhSrvAiDot", "warn");
        setDot("nhSrvBackendDot", "err");
        setText("nhSrvBackendVal", "离线");
        setText("nhHealthSummary", "连接失败");
      });

    fetch("/api/faults/active", { credentials: "same-origin" })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        var badge = document.getElementById("nhActiveBadge");
        if (!badge || !data) return;
        var count = Array.isArray(data.events) ? data.events.length : 0;
        if (count > 0) {
          badge.textContent = count > 99 ? "99+" : String(count);
          badge.classList.remove("hidden");
        } else {
          badge.classList.add("hidden");
        }
      })
      .catch(function () {});
  }

  fetch("/api/auth/me", { credentials: "same-origin" })
    .then(function (res) { return res.ok ? res.json() : null; })
    .then(function (data) {
      var user = data && data.user;
      var role = (user && user.role) || "";
      try {
        if (role) sessionStorage.setItem("nh_role", role);
        else sessionStorage.removeItem("nh_role");
        if (user) sessionStorage.setItem("nh_user", JSON.stringify({ username: user.username, role: user.role }));
        else sessionStorage.removeItem("nh_user");
      } catch (e) {}
      ensureAdminNav(role === "admin");
    })
    .catch(function () {});

  refreshSidebarStatus();
  setInterval(refreshSidebarStatus, 15000);

  // 悬停/聚焦导航时预取目标页面，切换更跟手
  function prefetchLink(href) {
    if (!href || href.charAt(0) !== "/") return;
    var key = "pf_" + href;
    if (prefetchLink[key]) return;
    prefetchLink[key] = true;
    var link = document.createElement("link");
    link.rel = "prefetch";
    link.href = href;
    document.head.appendChild(link);
  }
  document.addEventListener("mouseover", function (event) {
    var a = event.target && event.target.closest ? event.target.closest("a[href^='/']") : null;
    if (a) prefetchLink(a.getAttribute("href"));
  });
  document.addEventListener("focusin", function (event) {
    var a = event.target && event.target.closest ? event.target.closest("a[href^='/']") : null;
    if (a) prefetchLink(a.getAttribute("href"));
  });

  document.documentElement.classList.remove("nh-boot");
})();
