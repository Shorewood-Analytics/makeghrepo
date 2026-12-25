// Public browser configuration only. Register this app's HTTPS origin in Supabase Auth.
const identity = { url: "", publishableKey: "" };
const notice = document.querySelector("output");

async function mountAccount() {
  const { createClient } = await import("https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.49.4/+esm");
  const { auth } = createClient(identity.url, identity.publishableKey, {
    auth: { flowType: "pkce", detectSessionInUrl: true },
  });
  const panel = document.querySelector("#providers");
  const providers = panel.querySelectorAll("[data-provider]");
  const logout = document.querySelector("#logout");
  const toggle = document.querySelector("#toggle");
  function expand(open) {
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
  }
  auth.onAuthStateChange((_event, session) => {
    providers.forEach(button => { button.hidden = Boolean(session); });
    logout.hidden = !session;
    toggle.textContent = session?.user.email || "Account";
  });
  toggle.onclick = () => expand(panel.hidden);
  expand(location.hash === "#account");
  for (const button of providers) {
    button.onclick = async () => {
      const { error } = await auth.signInWithOAuth({
        provider: button.dataset.provider,
        options: { redirectTo: location.origin + "/" },
      });
      if (error) notice.textContent = "Sign-in unavailable. Check provider settings.";
    };
  }
  logout.onclick = async () => {
    const { error } = await auth.signOut();
    if (error) notice.textContent = "Sign-out failed. Try again.";
  };
  document.querySelector("#account").hidden = false;
}

async function start() {
  const response = await fetch("/app.wasm");
  const { instance } = await WebAssembly.instantiate(await response.arrayBuffer(), {
    app: {
      mount(configured) {
        if (configured) mountAccount().catch(() => { notice.textContent = "Sign-in unavailable."; });
        fetch("/api/status").then(response => response.json()).then(status => {
          if (typeof status.view?.text === "string") {
            document.querySelector("#app").textContent = status.view.text;
          }
        }).catch(() => { notice.textContent = "Status unavailable."; });
      },
    },
  });
  instance.exports.start(Number(Boolean(identity.url && identity.publishableKey)));
}
start().catch(() => { notice.textContent = "Could not load the web application."; });
