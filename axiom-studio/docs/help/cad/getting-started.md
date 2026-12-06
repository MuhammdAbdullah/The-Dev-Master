# Getting started with Mechanical CAD
Keywords: start, tour, first part, tutorial, begin
Roadmap: Command ribbon, feature tree, task pane, status bar; Parametric part from dimensions

Mechanical CAD builds parts as a history of features, like other parametric CAD tools. The ribbon is on top, the feature tree on the left, the 3D view in the middle and the Roadmap on the right.

## Your first part in six steps

1. **Sketch tab > Rectangle.** Drag a closed rectangle on the Top plane. Use **Smart dimension** to type its width and height.
2. **Features tab > Extrude.** Pick the sketch and type a depth. The solid appears and a row "Extrude 1" is added to the tree.
3. **Features tab > Hole.** Type X, Y and a diameter. The hole is drilled from the top face.
4. **Features tab > Fillet.** Choose an edge rule such as `vertical` and a radius.
5. **Undo with Ctrl+Z**, redo with Ctrl+Y. Every CAD edit is on the undo stack.
6. **Evaluate tab > Export STEP and STL**, or **Drawing tab > Make drawing**.

## Where to learn more

- Press **F1** over any ribbon button, or use **Tools > What's this** and click a button.
- **Tools > Tour** walks through the ribbon one step at a time.
- Everything you can do by hand can also be scripted: see the *Macros and the scripting API* topic.
- Greyed-out buttons marked "Planned" are not built yet; the Roadmap pane says what is missing.

Results are engineering estimates, not manufacturing or safety sign-off.
