import LoansAndDeposits from "@/components/accounting/LoansAndDeposits";

/** Every client's loans and fixed deposits the caller reaches, in one list (a list across clients stays firm-wide, the
 *  owner's decision of 7-12-2026, IST). One client's own are its Loans & FD tab in the client's Accounting (POST-A-678). */
export default function Page() {
  return <LoansAndDeposits />;
}
