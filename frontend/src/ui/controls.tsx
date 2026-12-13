import { forwardRef, type ComponentPropsWithoutRef } from "react";
import "./controls.css";

export type CapsuleButtonProps = ComponentPropsWithoutRef<"button"> & {
  variant?: "primary" | "secondary" | "tertiary" | "ghost" | "danger" | "danger-soft" | "outline";
  size?: "sm" | "md" | "lg";
  fullWidth?: boolean;
  isIconOnly?: boolean;
  isPending?: boolean;
  isDisabled?: boolean;
};

/**
 * Pure native button primitive owned by Facetmark's Porcelain & Obsidian system.
 * Preserves native click, Enter/Space activation, form semantics and forwarded ref
 * without third-party UI-kit event interception.
 */
export const CapsuleButton = forwardRef<HTMLButtonElement, CapsuleButtonProps>(function CapsuleButton(
  {
    children,
    className,
    style,
    type = "submit",
    disabled,
    isDisabled,
    isPending,
    variant: _variant,
    size: _size,
    fullWidth,
    isIconOnly: _isIconOnly,
    onClick,
    ...nativeProps
  },
  ref,
) {
  const unavailable = Boolean(disabled || isDisabled);
  return (
    <button
      ref={ref}
      type={type}
      disabled={unavailable}
      aria-busy={isPending || undefined}
      data-pending={isPending ? "true" : undefined}
      className={["fm-button", fullWidth ? "fm-full-width" : "", className].filter(Boolean).join(" ")}
      style={style}
      onClick={(event) => {
        if (unavailable || isPending) {
          event.preventDefault();
          return;
        }
        onClick?.(event);
      }}
      {...nativeProps}
    >
      {children}
    </button>
  );
});
