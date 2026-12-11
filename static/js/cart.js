(() => {
  const feedback = document.querySelector("[data-cart-feedback]");
  if (!feedback) {
    return;
  }

  const showFeedback = (message, isError = false) => {
    feedback.textContent = message;
    feedback.classList.remove("d-none", "alert-success", "alert-danger");
    feedback.classList.add(isError ? "alert-danger" : "alert-success");
    feedback.setAttribute("role", isError ? "alert" : "status");
    feedback.setAttribute("aria-live", isError ? "assertive" : "polite");
  };

  const updateSummary = (data) => {
    document.querySelectorAll("[data-cart-count]").forEach((element) => {
      element.textContent = data.cart_count;
    });
    document.querySelectorAll("[data-cart-total]").forEach((element) => {
      element.textContent = data.total;
    });

    const unavailableAlert = document.querySelector("[data-cart-unavailable]");
    if (unavailableAlert) {
      unavailableAlert.hidden = !data.unavailable_items;
    }

    const checkoutLink = document.querySelector("[data-cart-checkout]");
    if (checkoutLink) {
      checkoutLink.hidden = data.unavailable_items || data.item_count === 0;
    }

    const cartContent = document.querySelector("[data-cart-content]");
    if (cartContent) {
      cartContent.hidden = data.item_count === 0;
    }

    const emptyState = document.querySelector("[data-cart-empty]");
    if (emptyState) {
      emptyState.hidden = data.item_count !== 0;
    }
  };

  document.addEventListener("submit", async (event) => {
    const form = event.target;
    if (
      !(form instanceof HTMLFormElement) ||
      !form.matches(".cart-add-form, .cart-update-form, .cart-remove-form")
    ) {
      return;
    }

    event.preventDefault();
    const buttons = Array.from(form.querySelectorAll('button[type="submit"]'));
    const previousDisabledState = buttons.map((button) => button.disabled);
    buttons.forEach((button) => {
      button.disabled = true;
    });
    form.setAttribute("aria-busy", "true");

    try {
      const response = await fetch(form.action, {
        method: "POST",
        headers: { Accept: "application/json" },
        body: new FormData(form),
      });
      if (!response.headers.get("content-type")?.includes("application/json")) {
        throw new Error("The cart could not be updated. Please reload and try again.");
      }
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || "The cart could not be updated.");
      }

      if (form.matches(".cart-update-form")) {
        const cartItem = form.closest("[data-cart-item]");
        const quantityInput = form.querySelector("[name=quantity]");
        const subtotal = cartItem?.querySelector("[data-cart-subtotal]");
        quantityInput.value = data.item.quantity;
        if (subtotal) {
          subtotal.textContent = data.item.subtotal;
        }
        cartItem?.querySelector("[data-cart-item-warning]")?.remove();
      } else if (form.matches(".cart-remove-form")) {
        const cartItem = form.closest("[data-cart-item]");
        cartItem?.remove();
      }

      updateSummary(data);
      showFeedback(data.message);
    } catch (error) {
      showFeedback(
        error instanceof Error ? error.message : "The cart could not be updated.",
        true,
      );
    } finally {
      buttons.forEach((button, index) => {
        button.disabled = previousDisabledState[index];
      });
      form.removeAttribute("aria-busy");
    }
  });
})();
