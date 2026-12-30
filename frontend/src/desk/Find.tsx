// The new layout's Find (C32 step 3): the ranked list and the index board. Build and Playbook are the pages they always were.
import { useRoute } from "../ui/route";
import { findAt } from "./findLogic";
import IndexBoard from "./IndexBoard";
import Ranked from "./Ranked";

export default function Find() {
  const r = useRoute();
  return findAt(`${r.tab}/${r.sub}`)?.page.id === "index" ? <IndexBoard /> : <Ranked />;
}
