"use client";

/**
 * The customer form and the product form an import offers for a name it does not know, loaded when one is asked for and not with the page (POST-A-133). Each
 * brings the GSTIN and HSN look-ups with it. The frame of the shared dialog is drawn at once, so the click is answered while the code is on its way.
 */
import dynamic from "next/dynamic";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { Modal } from "@/components/ui/modal";

function FormOnItsWay({ title }: { title: string }) {
  return (
    <Modal title={title} onClose={() => {}}>
      <LoadingRegion label="Opening the form"><SkeletonText lines={5} /></LoadingRegion>
    </Modal>
  );
}

export const LazyCustomerFormModal = dynamic(() => import("@/components/customers/CustomerFormModal").then((m) => m.CustomerFormModal), {
  ssr: false, loading: () => <FormOnItsWay title="Customer" />,
});

export const LazyProductServiceFormModal = dynamic(() => import("@/components/catalogue/ProductServiceFormModal").then((m) => m.ProductServiceFormModal), {
  ssr: false, loading: () => <FormOnItsWay title="Product or service" />,
});
