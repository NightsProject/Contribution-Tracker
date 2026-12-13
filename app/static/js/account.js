(() => {
  const modal = document.getElementById('delete-modal');
  const openButton = document.querySelector('[data-open-delete-modal]');
  if (!modal || !openButton) return;

  const confirmationInput = modal.querySelector('input[name="confirmation"]');
  const closeButtons = modal.querySelectorAll('[data-close-delete-modal]');
  let previouslyFocused = null;

  function openModal() {
    previouslyFocused = document.activeElement;
    modal.classList.add('open');
    document.body.classList.add('modal-open');
    window.setTimeout(() => confirmationInput?.focus(), 0);
  }

  function closeModal() {
    modal.classList.remove('open');
    document.body.classList.remove('modal-open');
    if (confirmationInput) confirmationInput.value = '';
    if (previouslyFocused instanceof HTMLElement) previouslyFocused.focus();
  }

  openButton.addEventListener('click', openModal);
  closeButtons.forEach((button) => button.addEventListener('click', closeModal));
  modal.addEventListener('click', (event) => {
    if (event.target === modal) closeModal();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && modal.classList.contains('open')) closeModal();
  });
})();
