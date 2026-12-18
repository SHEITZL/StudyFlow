import type { ReactNode } from "react";
import HelpHint from "./HelpHint";

type Props = {
  children: ReactNode;
  help: string;
  className?: string;
};

export default function HelpColumnHeader({ children, help, className }: Props) {
  return (
    <th scope="col" className={className} title={help}>
      {children}<HelpHint />
    </th>
  );
}
