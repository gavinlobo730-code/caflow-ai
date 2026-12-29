"use client";

import type { SacOption } from "@/lib/billing/practiceSac";
import { type ControlSize, Select } from "@/components/ui/field";

/**
 * The service code (SAC) a Partner chooses for the practice's fees (POST-A-606). The first choice is "Choose a code", never a code:
 * the product has no default, because which kind of service a fee is for is the Partner's answer. The list is the server's.
 */
export function PracticeSacSelect({ id, options, value, onChange, disabled, className, size, ariaLabel }: {
  id?: string;
  options: readonly SacOption[];
  value: string;
  onChange: (code: string) => void;
  disabled?: boolean;
  className?: string;
  size?: ControlSize;
  ariaLabel?: string;
}) {
  return (
    <Select id={id} aria-label={ariaLabel} value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled}
      size={size} className={className}>
      <option value="">Choose a code</option>
      {options.map((o) => <option key={o.code} value={o.code}>{o.code} · {o.description}</option>)}
    </Select>
  );
}
