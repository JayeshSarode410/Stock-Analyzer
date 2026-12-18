// Pages without data: just header/footer + auth state.
UI.layout(document.body.dataset.page || 'methodology', { requireLogin: false });
