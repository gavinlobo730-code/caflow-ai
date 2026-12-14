import { AI_NAME } from "@/lib/brand";
export const metadata = {
  title: `${AI_NAME} — Client Portal`,
  description: `Client portal powered by ${AI_NAME}`,
};

export default function PortalLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
