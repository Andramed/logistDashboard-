// Exemple de introducere. Regulile de validare rămân în domain.py.
export type FieldGuide = { example: string; hint: string };

const time = { example: "04:30", hint: "HH:MM · ex. 04:30" };
export const guides = {
  date: { example: "2026-12-29", hint: "AAAA-LL-ZZ · ex. 2026-12-29" },
  time,
  time_from: time,
  time_to: { example: "05:15", hint: "HH:MM · ex. 05:15" },
  company: { example: "LTM", hint: "Codul companiei · ex. LTM" },
  fleet: { example: "007", hint: "Păstrează zerourile · ex. 007" },
  truck: { example: "LTM007", hint: "Companie și nr. de bord · ex. LTM007" },
  route: { example: "DKV509", hint: "Prefix și cifre · ex. DKV509" },
};

// Doar prefixele interpretate de identifiers() din toyota_rules.py.
// GEF și CEV pot conține și litere, fără un format numeric impus.
export function headerGuide(label: string): FieldGuide | undefined {
  const prefix = label.trim().toUpperCase().replace(/:+$/, "");
  if (["LTM", "ZTM", "TCL", "RTS"].includes(prefix))
    return { example: "007", hint: `Ex. 007 sau ${prefix}007` };
  if (["DKV", "DDV", "CAP", "DAS", "DDP"].includes(prefix))
    return { example: "509", hint: `Ex. 509 sau ${prefix}509` };
}
