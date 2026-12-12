"use strict";

const form = document.querySelector("#application");
const result = document.querySelector("#result");
const check = document.querySelector("#check");

form.addEventListener("submit", (event) => {
  event.preventDefault();

  for (const field of form.querySelectorAll('input[type="text"], input:not([type]), input[type="tel"]')) {
    field.value = field.value.trim();
  }

  if (form.reportValidity()) {
    result.textContent = "All required details are complete.";
  }
});

form.addEventListener("input", () => {
  result.textContent = "";
});

check.disabled = false;
