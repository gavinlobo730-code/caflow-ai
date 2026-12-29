"use client";

/**
 * The employee form, loaded when it is asked for and not before (POST-A-133). Three screens and the sign-in links panel open it, and each had the whole form in what
 * it loads first. The shared dialog's own frame is drawn at once, so the click is answered while the code is on its way.
 */
import dynamic from "next/dynamic";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { Modal } from "@/components/ui/modal";

export const LazyAddEmployeeModal = dynamic(() => import("@/components/payroll/AddEmployeeModal").then((m) => m.AddEmployeeModal), {
  ssr: false,
  loading: () => (
    <Modal title="Add Employee" onClose={() => {}} maxWidthClass="max-w-lg">
      <LoadingRegion label="Opening the form"><SkeletonText lines={6} /></LoadingRegion>
    </Modal>
  ),
});
