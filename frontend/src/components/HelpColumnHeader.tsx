import type { ReactNode } from "react";

type Props = {
  children: ReactNode;
  help: string;
  className?: string;
};

export default function HelpColumnHeader({ children, help, className }: Props) {
  return (
    <th scope="col" className={className} title={help}>
      {children}<span className="help" aria-hidden="true">ⓘ</span>
    </th>
  );
}
