import { html, useState } from "../vendor/preact-htm.js";
import { api, attempt, set, store, useStore } from "./store.js";

export function SignIn() {
  const { state } = useStore();
  const [way, setWay] = useState("browser");
  const [value, setValue] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const l = state.login;
  const post = async (path, body) => {
    const login = await attempt(() => api(path, body));
    if (login) set({ state: { ...store.state, login } });
    return login;
  };
  const answer = async (e) => { e.preventDefault(); if (await post("gog/answer", { value })) setValue(""); };
  const cancel = html`<button type="button" onClick=${() => post("gog/cancel", {})}>Cancel</button>`;

  if (l.state === "working") return html`<div class="signin"><p role="status">Talking to GOG…</p>${cancel}</div>`;
  if (l.state === "need_code" || l.state === "need_totp") return html`<form class="signin" onSubmit=${answer}>
    <label class="field"><span>${l.state === "need_code" ? "The 4-character code GOG emailed you" : "The 6-digit code from your authenticator app"}</span>
      <input value=${value} autocomplete="one-time-code" autofocus onInput=${(e) => setValue(e.target.value)} /></label>
    <div class="row"><button class="primary" disabled=${!value.trim()}>Continue</button>${cancel}</div></form>`;
  if (l.state === "need_url") return html`<form class="signin" onSubmit=${answer}><ol class="steps">
      <li><a class="button primary" href=${l.url} target="_blank" rel="noreferrer">Open GOG sign-in</a></li>
      <li>Sign in there. You'll land on a blank page or an error page, which is expected.</li>
      <li><label class="field"><span>Copy that page's full address and paste it here</span><input value=${value} placeholder="https://embed.gog.com/on_login_success?…code=…" onInput=${(e) => setValue(e.target.value)} /></label></li></ol>
    <div class="row"><button class="primary" disabled=${!value.trim()}>Finish signing in</button>${cancel}</div></form>`;
  return html`<div class="signin">${l.state === "failed" && html`<p class="problem" role="alert">${l.error}</p>`}
    <div class="segmented" role="group" aria-label="How to sign in"><button aria-pressed=${way === "browser"} onClick=${() => setWay("browser")}>With my browser</button><button aria-pressed=${way === "password"} onClick=${() => setWay("password")}>With email and password</button></div>
    ${way === "browser" ? html`<p>You sign in on GOG's own page, so GoGetter never sees your password. This also works when GOG asks for a captcha.</p><button class="primary" onClick=${() => post("gog/login", {})}>Start sign-in</button>`
      : html`<form onSubmit=${async (e) => { e.preventDefault(); if (await post("gog/login", { email, password })) setPassword(""); }}>
        <label class="field"><span>Email</span><input type="email" autocomplete="username" required value=${email} onInput=${(e) => setEmail(e.target.value)} /></label>
        <label class="field"><span>Password</span><input type="password" autocomplete="current-password" required value=${password} onInput=${(e) => setPassword(e.target.value)} /></label>
        <p class="dim">Passed once to lgogdownloader and not stored. If GOG shows a captcha, you'll continue in your browser.</p><button class="primary">Sign in</button></form>`}</div>`;
}
