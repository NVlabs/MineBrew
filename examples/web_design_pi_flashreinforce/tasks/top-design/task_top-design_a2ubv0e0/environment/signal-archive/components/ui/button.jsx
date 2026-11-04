import React from "react";
export function Button({variant="default", className="", ...props}) {
  return <button className={`ui-button ${variant === "outline" ? "ui-button-outline" : variant === "ghost" ? "ui-button-ghost" : "ui-button-default"} ${className}`} {...props}/>;
}
