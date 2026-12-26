/** The two small figure layouts the payroll screens share: a tile with an icon, and a label beside its figure. */
export function PayrollTile({ icon, label, value }: { icon: React.ReactNode; label: string; value: string | number }) {
  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
      <div className="flex items-center gap-1.5 mb-1">{icon}<span className="text-3xs text-ps-hint">{label}</span></div>
      <p className="text-2xl max-sm:text-base font-bold tabular-nums text-ps-ink">{value}</p>
    </div>
  );
}

export function SummaryRow({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-3xs text-ps-hint">{label}</p>
      <p className="text-sm font-semibold text-ps-ink">{value}</p>
    </div>
  );
}
