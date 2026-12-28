import { LEFT_OUT_OF_THE_FUND } from "@/lib/payroll/welfareFund";

/** Whether the Labour Welfare Fund Act of the employee's State leaves this employee out (POST-A-934). Shown for the States whose fund payroll works out. */
export function WelfareFundField({ state, value, onChange }: { state: string; value: string; onChange: (value: string) => void }) {
  const reasons = LEFT_OUT_OF_THE_FUND[state];
  if (!reasons) return null;
  return (
    <div className="col-span-2 max-sm:col-span-1">
      <label htmlFor="lwf-left-out-as" className="block text-xs font-medium text-ps-body mb-1">Labour Welfare Fund</label>
      <select id="lwf-left-out-as" className="w-full border rounded-lg px-3 py-2 text-sm" value={value} onChange={e => onChange(e.target.value)}>
        <option value="">Counted: the State&apos;s fund is taken for them</option>
        {reasons.map(r => <option key={r.value} value={r.value}>Left out: {r.label.charAt(0).toLowerCase() + r.label.slice(1)}</option>)}
      </select>
      <span className="block text-3xs text-ps-hint mt-1 leading-tight">
        Taken only once Payroll Setup says the State&apos;s Act reaches this client.
      </span>
    </div>
  );
}
