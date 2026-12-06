# Macros and the scripting API
Tools: Macro console, Record macro
Keywords: python, script, record, automate, cad_api, macro

**Tools > Macro console** opens a Python editor with Run, Record, Save as, Load and Delete.

> **Warning.** A macro is ordinary Python. It runs inside Axiom Studio with your user rights and is **not sandboxed**: it can read, change or delete any file you can. Run only macros you wrote or trust. The first run of a session asks for confirmation.

## Recording

Press **Record**, work normally (sketches, features, edits, suppress, delete, components, mates, units), press **Stop**. Your actions appear as `cad.*` calls. Sketch edits are recorded as the whole sketch. Features that use clicked faces or edges (`picked`) cannot be replayed exactly; the recorder leaves a note on that line.

## Running

**Run** executes the script as **one undo step**. If a line fails, the macro stops, everything it changed is rolled back and the message names the line. Saved macros live in the project folder `cad/macros/`.

## The API

`cad` is a `CadApi` (module `axiom.cad_api`). It calls the same code as the buttons, so undo, history and rebuild behave the same.

```python
cad.set_units("MMGS")
s = cad.new_sketch("Top plane")
cad.add_rect(s, -20, -15, 40, 30)      # x, y, width, height
cad.extrude(s, 10)
cad.hole(-12, 0, d=4)
cad.fillet(2, edges="vertical")
print(cad.volume())                    # mm^3
cad.export_step("out.step")
```

Other calls: `add_circle`, `add_line`, `add_arc`, `cut`, `revolve`, `chamfer`, `shell`, `linear_pattern`, `circular_pattern`, `mirror`, `add_feature(tool, values)`, `update_feature`, `suppress`, `unsuppress`, `delete_feature`, `set_rollback`, `add_component`, `add_fastener`, `add_mate`, `move_component`, `remove_component`, `add_configuration`, `set_active_configuration`, `set_sheet_format`, `auto_dimensions`, `make_drawing`, `check`, `undo`, `redo`, `group(name)`.
