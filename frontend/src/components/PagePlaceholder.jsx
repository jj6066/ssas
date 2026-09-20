import React from "react";
import { Construction } from "lucide-react";

export default function PagePlaceholder({ icon: Icon = Construction, title, description }) {
  return (
    <div className="flex flex-col items-center justify-center min-h-[60vh] text-center">
      <div className="flex items-center justify-center w-16 h-16 rounded-2xl bg-muted text-muted-foreground mb-5">
        <Icon className="w-8 h-8" strokeWidth={1.6} />
      </div>
      <h2 className="font-display text-2xl font-bold text-foreground mb-2">{title}</h2>
      <p className="text-muted-foreground max-w-md">{description}</p>
    </div>
  );
}