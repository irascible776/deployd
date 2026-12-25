"use client";

interface ConfirmRemoveModalProps {
  projectName: string | null;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ConfirmRemoveModal({
  projectName,
  busy = false,
  onCancel,
  onConfirm,
}: ConfirmRemoveModalProps) {
  if (!projectName) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ background: "rgba(8, 14, 18, 0.65)", backdropFilter: "blur(8px)" }}
      onClick={onCancel}
    >
      <div
        className="bento-tile tile-lagoon w-full max-w-sm space-y-5 p-6"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="space-y-1.5">
          <h3 className="text-base font-semibold text-[#ebf5f7]">
            Remove {projectName}?
          </h3>
          <p className="text-xs leading-relaxed text-muted">
            Stops the container, clears the URL, and removes its stored configuration.
          </p>
        </div>
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={busy}
            className="pill-btn"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={busy}
            className="pill-danger"
          >
            {busy ? "Removing…" : "Remove"}
          </button>
        </div>
      </div>
    </div>
  );
}

