import type { ReactNode } from "react";
import { tokens } from "./tokens";

type Props = {
  children: ReactNode;
  onClick?: () => void;
  title?: string;
};

export function Card({ children, onClick, title }: Props) {
  const style = {
    background: tokens.color.surface,
    border: `1px solid ${tokens.color.border}`,
    borderRadius: tokens.radius.md,
    padding: tokens.space(4),
    cursor: onClick ? "pointer" : "default",
    boxShadow: "0 1px 0 rgba(15,23,42,0.04)",
  };
  const body = (
    <>
      {title && <h3 style={{ margin: 0, marginBottom: tokens.space(2), fontSize: 14 }}>{title}</h3>}
      {children}
    </>
  );
  if (!onClick) {
    return (
      <section data-testid="card" style={style}>
        {body}
      </section>
    );
  }
  return (
    // biome-ignore lint/a11y/useSemanticElements: a <button> may only hold phrasing content and the card holds headings and blocks; the div carries the button role, focus and Enter/Space handling.
    <div
      role="button"
      tabIndex={0}
      onClick={onClick}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onClick()}
      data-testid="card"
      style={style}
    >
      {body}
    </div>
  );
}
