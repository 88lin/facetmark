import { forwardRef, useState, type ComponentPropsWithoutRef } from "react";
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
 * Preserves native click, Enter/Space activation, data-pressed state, form semantics
 * and forwarded ref without third-party UI-kit event interception.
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
    onPointerDown,
    onPointerUp,
    onPointerCancel,
    onPointerLeave,
    onKeyDown,
    onKeyUp,
    onBlur,
    ...nativeProps
  },
  ref,
) {
  const unavailable = Boolean(disabled || isDisabled);
  const [pressed, setPressed] = useState(false);
  return (
    <button
      ref={ref}
      type={type}
      disabled={unavailable}
      aria-busy={isPending || undefined}
      data-pending={isPending ? "true" : undefined}
      data-pressed={pressed && !unavailable ? "true" : undefined}
      className={["fm-button", fullWidth ? "fm-full-width" : "", className].filter(Boolean).join(" ")}
      style={style}
      onPointerDown={(event) => {
        if (!unavailable && event.button === 0) setPressed(true);
        onPointerDown?.(event);
      }}
      onPointerUp={(event) => {
        setPressed(false);
        onPointerUp?.(event);
      }}
      onPointerCancel={(event) => {
        setPressed(false);
        onPointerCancel?.(event);
      }}
      onPointerLeave={(event) => {
        setPressed(false);
        onPointerLeave?.(event);
      }}
      onKeyDown={(event) => {
        onKeyDown?.(event);
        if (!unavailable && !event.defaultPrevented && (event.key === "Enter" || event.key === " ")) {
          setPressed(true);
        }
      }}
      onKeyUp={(event) => {
        setPressed(false);
        onKeyUp?.(event);
      }}
      onBlur={(event) => {
        setPressed(false);
        onBlur?.(event);
      }}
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
