-- Structural export only. No caller-provided names or tactics cross this boundary.
open Lean Meta
namespace CrucibleRead

partial def term (xs : Array Expr) (e : Expr) : MetaM Json := do
  let e := e.consumeMData
  if e.hasMVar then throwError "unresolved operand"
  if e.isFVar then
    let some i := xs.idxOf? e | throwError "foreign variable"
    return toJson ("v" ++ toString i)
  let args := e.getAppArgs
  if e.isAppOfArity ``OfNat.ofNat 3 && args[0]!.isConstOf ``Nat then
    let some n := args[1]!.rawNatLit? | throwError "not a literal"
    return toJson n
  if e.isAppOfArity ``Int.ofNat 1 then
    return .arr #[.str "Int.ofNat", ← term xs args[0]!]
  if args.size == 4 && (e.isAppOf ``LT.lt || e.isAppOf ``LE.le) then
    let op := if e.isAppOf ``LT.lt then "<" else "≤"
    return .arr #[.str op, ← term xs args[2]!, ← term xs args[3]!]
  if args.size == 6 && (e.isAppOf ``HMod.hMod || e.isAppOf ``HAdd.hAdd) then
    let op := if e.isAppOf ``HMod.hMod then "%" else "+"
    return .arr #[.str op, ← term xs args[4]!, ← term xs args[5]!]
  throwError "unsupported order operand"

def read (type : Expr) : MetaM Json :=
  forallTelescope type fun xs body => do
    let mut names := #[]
    let mut facts := #[]
    for x in xs do
      let ty ← inferType x
      if ty.isConstOf ``Nat && facts.isEmpty then names := names.push x
      else facts := facts.push (← term names ty)
    return Json.mkObj [("schema", .str "crucible.order.v1"), ("variables", toJson names.size),
      ("assumptions", .arr facts), ("goal", ← term names body)]
end CrucibleRead
