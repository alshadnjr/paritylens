import checkoutAfter from "../../examples/checkout_after.py?raw";
import checkoutBefore from "../../examples/checkout_before.py?raw";
import discountAfter from "../../examples/discount_after.py?raw";
import discountBefore from "../../examples/discount_before.py?raw";
import rosterAfter from "../../examples/roster_after.py?raw";
import rosterBefore from "../../examples/roster_before.py?raw";

export type Intent = "show" | "none" | "rule";
export interface Work {
  before: string;
  after: string;
  intent: Intent;
  rule: string;
}

export const EXAMPLES: (Work & { name: string })[] = [
  { name: "A tidy-up at the checkout", before: checkoutBefore, after: checkoutAfter, intent: "show", rule: "" },
  { name: "A new discount", before: discountBefore, after: discountAfter, intent: "rule", rule: "total > 1000" },
  { name: "A team’s best player", before: rosterBefore, after: rosterAfter, intent: "none", rule: "" },
];
