/* 所有页面共用的登录态检查与右上角账号下拉菜单（个人资料 / 安全与访问 / 登出）。 */
(async function () {
  let user = null;
  try {
    const res = await fetch("/api/auth/me", { credentials: "same-origin" });
    if (res.status === 401) { location.href = "/login"; return; }
    const data = await res.json();
    user = data.user;
  } catch (error) {
    location.href = "/login";
    return;
  }
  window.__nhUser = user;
  try {
    if (user && user.role) sessionStorage.setItem("nh_role", user.role);
    if (user) sessionStorage.setItem("nh_user", JSON.stringify({ username: user.username, role: user.role }));
  } catch (e) {}

  const box = document.querySelector(".badges");
  if (!box) return;

  const initial = String(user.username || "U").slice(0, 1).toUpperCase();
  const roleLabel = user.role === "admin" ? "管理员" : "用户";

  const chip = document.createElement("button");
  chip.type = "button";
  chip.className = "badge user-trigger";
  chip.setAttribute("aria-haspopup", "menu");
  chip.setAttribute("aria-expanded", "false");

  const miniAv = document.createElement("span");
  miniAv.className = "user-trigger-avatar";
  miniAv.textContent = initial;
  const nameSpan = document.createElement("span");
  nameSpan.className = "user-trigger-name";
  nameSpan.textContent = user.username;
  const caret = document.createElement("span");
  caret.className = "user-trigger-caret";
  caret.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.2 6.2 8 10l3.8-3.8"/></svg>';
  chip.append(miniAv, nameSpan, caret);
  box.appendChild(chip);

  const ICONS = {
    profile: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4.5 20a7.5 7.5 0 0 1 15 0"/></svg>',
    security: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 19 6v6c0 4.5-3 7.8-7 9-4-1.2-7-4.5-7-9V6l7-3Z"/><path d="m9.2 12.2 2 2 3.8-4"/></svg>',
    logout: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>',
  };

  function closeMenu() {
    const menu = document.getElementById("nhUserMenu");
    if (menu) menu.remove();
    chip.setAttribute("aria-expanded", "false");
    document.removeEventListener("click", onOutsideClick);
    document.removeEventListener("keydown", onKeyDown);
  }
  function onOutsideClick(e) {
    const menu = document.getElementById("nhUserMenu");
    if (menu && !menu.contains(e.target) && !chip.contains(e.target)) closeMenu();
  }
  function onKeyDown(e) {
    if (e.key === "Escape") closeMenu();
  }

  function goTo(href) {
    closeMenu();
    if (window.__nhNavigate) {
      window.__nhNavigate(href);
    } else {
      location.href = href;
    }
  }

  function openMenu() {
    if (document.getElementById("nhUserMenu")) {
      closeMenu();
      return;
    }
    const menu = document.createElement("div");
    menu.id = "nhUserMenu";
    menu.className = "user-popover";
    menu.setAttribute("role", "menu");

    const head = document.createElement("div");
    head.className = "user-popover-head";
    const bigAv = document.createElement("span");
    bigAv.className = "user-popover-avatar";
    bigAv.textContent = initial;
    const info = document.createElement("div");
    info.className = "user-popover-info";
    const title = document.createElement("strong");
    title.textContent = user.username;
    const sub = document.createElement("small");
    sub.textContent = user.role === "admin" ? "管理员" : "普通用户";
    info.append(title, sub);
    head.append(bigAv, info);

    const group1 = document.createElement("div");
    group1.className = "user-popover-group";
    [
      { label: "个人资料", icon: ICONS.profile, href: "/account?tab=profile" },
      { label: "安全与访问", icon: ICONS.security, href: "/account?tab=security" },
    ].forEach(item => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "user-popover-item";
      btn.setAttribute("role", "menuitem");
      btn.innerHTML = item.icon;
      const txt = document.createElement("span");
      txt.textContent = item.label;
      btn.appendChild(txt);
      btn.onclick = () => goTo(item.href);
      group1.appendChild(btn);
    });

    const group2 = document.createElement("div");
    group2.className = "user-popover-group user-popover-foot";
    const outBtn = document.createElement("button");
    outBtn.type = "button";
    outBtn.className = "user-popover-item danger";
    outBtn.setAttribute("role", "menuitem");
    outBtn.innerHTML = ICONS.logout;
    const outTxt = document.createElement("span");
    outTxt.textContent = "登出";
    outBtn.appendChild(outTxt);
    outBtn.onclick = () => {
      closeMenu();
      if (window.__nhConfirmLogout) {
        window.__nhConfirmLogout();
      } else {
        fetch("/api/auth/logout", { method: "POST" }).finally(() => { location.href = "/login"; });
      }
    };
    group2.appendChild(outBtn);

    menu.append(head, group1, group2);
    document.body.appendChild(menu);

    const rect = chip.getBoundingClientRect();
    menu.style.top = `${Math.round(rect.bottom + 8)}px`;
    menu.style.right = `${Math.max(12, Math.round(window.innerWidth - rect.right))}px`;
    chip.setAttribute("aria-expanded", "true");
    setTimeout(() => {
      document.addEventListener("click", onOutsideClick);
      document.addEventListener("keydown", onKeyDown);
    }, 0);
  }

  chip.onclick = (event) => {
    event.stopPropagation();
    openMenu();
  };
})();
