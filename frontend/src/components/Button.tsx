import { forwardRef, type ButtonHTMLAttributes } from "react";
import { cn } from "../lib/cn";

type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "md" | "sm";

const variants: Record<Variant, string> = {
  primary: "bg-forest text-parchment hover:bg-forest/92 shadow-sm",
  secondary: "bg-white text-forest border border-line hover:bg-sage/60",
  ghost: "bg-transparent text-forest hover:bg-sage/70",
  danger: "bg-terracotta text-white hover:bg-terracotta/90",
};
const sizes: Record<Size, string> = {
  md: "min-h-11 px-5 py-2.5 text-sm",
  sm: "min-h-10 px-4 py-2 text-sm",
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "primary", size = "md", type = "button", ...props }, ref) => (
    <button
      ref={ref}
      type={type}
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-full font-medium transition-all duration-200 disabled:cursor-not-allowed disabled:opacity-50",
        variants[variant],
        sizes[size],
        className,
      )}
      {...props}
    />
  ),
);
Button.displayName = "Button";
