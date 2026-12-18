/** WebKit doesn't focus a button when it's tapped. Native dialogs remember
 * the focused element on open, including when a second dialog is nested. */
export function openDialog(dialog: HTMLDialogElement | null, trigger: HTMLButtonElement) {
  if (!dialog || dialog.open) return;
  trigger.focus({ preventScroll: true });
  dialog.showModal();
}
