document.addEventListener("DOMContentLoaded", () => {
  const forms = document.querySelectorAll("form");
  forms.forEach((form) => {
    form.addEventListener("submit", () => {
      const btn = form.querySelector("button[type='submit'], input[type='submit']");
      if (btn && !btn.dataset.noLock) {
        btn.dataset.originalText = btn.value || btn.textContent;
        if (btn.tagName === "INPUT") {
          btn.value = "Processing...";
        } else {
          btn.textContent = "Processing...";
        }
      }
    });
  });
});