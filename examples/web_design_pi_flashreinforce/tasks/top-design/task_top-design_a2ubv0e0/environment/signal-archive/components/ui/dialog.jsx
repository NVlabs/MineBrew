"use client";
import * as Primitive from "@radix-ui/react-dialog";
import { Button } from "./button";
export const Dialog = Primitive.Root;
export const DialogTrigger = Primitive.Trigger;
export const DialogTitle = Primitive.Title;
export const DialogDescription = Primitive.Description;
export function DialogContent({children, className="", ...props}) {
  return <Primitive.Portal><Primitive.Overlay className="ui-dialog-overlay"/><Primitive.Content className={`ui-dialog ${className}`} {...props}>
    {children}<Primitive.Close asChild><Button variant="ghost" className="ui-dialog-close" aria-label="Close listening room">Close ×</Button></Primitive.Close>
  </Primitive.Content></Primitive.Portal>;
}
