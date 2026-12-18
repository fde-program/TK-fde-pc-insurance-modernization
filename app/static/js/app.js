document.documentElement.classList.add("js");

for (const button of document.querySelectorAll("[data-disclosure-button]")) {
  const target = document.getElementById(button.dataset.disclosureButton);
  if (!target) continue;
  button.addEventListener("click", () => {
    const willOpen = !target.classList.contains("is-open");
    target.classList.toggle("is-open", willOpen);
    button.setAttribute("aria-expanded", String(willOpen));
    if (willOpen) target.querySelector('input:not([type="hidden"]), select, textarea')?.focus();
  });
}

for (const form of document.querySelectorAll("[data-progressive-form]")) {
  form.addEventListener("submit", () => {
    const submit = form.querySelector("button[type='submit']");
    if (!submit) return;
    submit.setAttribute("aria-busy", "true");
    submit.classList.add("is-loading");
    submit.disabled = true;
  });
}

// Policy search (Week 2): send the search in the background and swap in only the
// search section, so reloading the claim page never asks to resend the form. The
// search text goes in the request body only: never in the address, never stored.
// Without this script the form still posts normally.
document.addEventListener("submit", async (event) => {
  const form = event.target.closest("[data-background-search]");
  if (!form || !window.fetch || !window.DOMParser) return;
  event.preventDefault();
  const submit = form.querySelector("button[type='submit']");
  if (submit) {
    submit.setAttribute("aria-busy", "true");
    submit.classList.add("is-loading");
    submit.disabled = true;
  }
  try {
    const response = await fetch(form.action, {
      method: "POST",
      body: new FormData(form),
      credentials: "same-origin",
    });
    if (!response.ok) throw new Error("search failed");
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    const fresh = page.querySelector("[data-policy-search]");
    const current = form.closest("[data-policy-search]");
    if (!fresh || !current) throw new Error("search section missing");
    current.replaceWith(fresh);
    const heading = fresh.querySelector("h2");
    if (heading) {
      heading.setAttribute("tabindex", "-1");
      heading.focus({ preventScroll: true });
    }
    fresh.scrollIntoView({ block: "start" });
  } catch {
    form.submit();
  }
});
