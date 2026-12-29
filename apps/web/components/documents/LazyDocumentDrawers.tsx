"use client";

/**
 * The drawer a sales invoice or a purchase bill opens in, and the catalogue a line's picker opens over the document, loaded when one is opened and not before
 * (POST-A-133). Each was part of its screen's first load, though a person who only reads the list never opens it. While the code is on its way the drawer's own frame is drawn, so the click is answered at once.
 */
import dynamic from "next/dynamic";
import { Drawer } from "@/components/ui/drawer";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

function OnItsWay({ what }: { what: string }) {
  return (
    <Drawer open onClose={() => {}} title={what} widthClass="sm:max-w-lg">
      <LoadingRegion label={`Opening the ${what.toLowerCase()}`} className="p-5"><SkeletonText lines={8} /></LoadingRegion>
    </Drawer>
  );
}

export const LazyInvoiceViewDrawer = dynamic(() => import("@/components/invoices/InvoiceViewDrawer").then((m) => m.InvoiceViewDrawer), {
  ssr: false, loading: () => <OnItsWay what="Invoice" />,
});

export const LazyProductServiceManagerPanel = dynamic(() => import("@/components/catalogue/ProductServiceManagerPanel").then((m) => m.ProductServiceManagerPanel), {
  ssr: false, loading: () => <OnItsWay what="Products and services" />,
});

export const LazyPurchaseBillViewDrawer = dynamic(() => import("@/components/purchases/PurchaseBillViewDrawer").then((m) => m.PurchaseBillViewDrawer), {
  ssr: false, loading: () => <OnItsWay what="Bill" />,
});
