# Changelog

```
v8:
  * Connects by itself: at start-up a Connecting screen shows while the app
    tries each serial port (the last good one first) and connects to the
    one the controller answers on; it closes once connected. A dropped link
    (cable pulled, controller off) is detected and reconnected.
  * Connection controls moved from the top bar to Settings > Connection.
    The top bar keeps only the status pill (click it to open that tab).
  * Operators can save and load Torque Setup profiles.
  * Font: Windows' own UI font (Segoe UI Variable on Windows 11, Segoe UI
    on Windows 10). The bundled Inter font is gone.

v7:
  * FIX: torque values were wrong after switching the controller to another
    unit. Step torque is kgf.cm on the wire whatever unit the controller
    shows; the app now learns the unit (ANS108 / DATA100) and converts every
    step torque, HI / LO torque and tool range on read and write.
  * Dashboard shows the set torque (with HI / LO, program and step) and the
    torque unit of the step the controller is running.
  * Operator and engineer sign-in with separate passwords. Operators get the
    Torque Setup page: set torque, HI / LO torque, torque unit and RPM, with
    Load and Write. Engineers keep Settings and Advanced.

v2 changes:
  * Whole UI simplified: 4 tabs instead of 5, bigger type, less clutter,
    expert-only controls moved to a single "Advanced" tab.
  * BUG FIX: reading current settings back from the controller no longer
    contaminates the write template with fields the write command doesn't
    use. {ANS108} (controller-settings read) and the Job-Sequence branch of
    {ANS124} use a different field layout than their matching write
    commands ({CMD103}, {CMD123}) - copying them in verbatim risked
    corrupting a later write with garbage (serial numbers, bit-strings)
    in the wrong slots. Both now show the raw read-back for reference
    instead of silently mis-mapping it onto the write form.
  * BUG FIX: reading Tightening Step / Program now only overwrites the
    specific fields this app understands, instead of adopting the whole
    answer (which has extra trailing fields the write frame doesn't) as
    the new template.

v3 fixes (checked against the decompiled vendor app, see
docs/PROTOCOL.md):
  * Ack is {CMD100,<PC time>,1,1,} after DATA100/REQ100/REQ101/ANS108/
    ANS116/ANS124/ANS155/ANS156 (was a CMD116 "echo"; REQ105 no longer acked).
  * Controller settings {CMD103}: all 16 slots mapped. Torque unit is slot 2;
    slot 7 is Output Select (writing the unit there could cut RS232 off).
    {ANS108} read-back now fills each value into its own CMD103 slot.
  * Program {CMD122}: steps were one slot off and NG Stop / OK ALL Stop were
    swapped. The calibration formula is read from the controller instead of
    a hard-coded 164/-164; REC bits are only sent on firmware >= 2.004.
  * Step {CMD121}: KP/KI/torque increase/slope are kept from the read-back.
  * Step/Program "Write to controller" crashed (missing 'preview') - fixed.
  * Job sequence {CMD123}: two frames (seq 1-25, 26-50) with program +
    repeat pairs; job read-back is decoded.
  * REQ101 barcodes containing commas are no longer cut short.
  * OK/NG/OKALL counters match the vendor app; Clear Table no longer
    re-logs the last result.
  * The whole UI scales with the window (AutoScale) for any display size.

v5 redesign (operator-first, Samsung One UI-inspired):
  * Bold, colourful One UI-style look with Light and Dark themes (switch in
    the top bar, remembered). SF Pro font when installed, otherwise the
    bundled Inter (fonts/, free licence, made to look like SF Pro).
  * Dashboard is the one operator page, in four calm rows: always-armed
    "Scan part" bar with the active part / big solid-colour result card with
    OK, NG and OK ALL counters / four colourful key figures / torque curve
    and recent results. Controller details moved to the Data Log page.
  * Scanning needs no click: the scan field re-arms itself every second and
    scanner keystrokes are caught on every page.
  * Responsive: two columns on wide screens, one column on smaller ones with
    a colourful icon-only sidebar; opens maximized; scales up to 4K.
  * Fixes: torque curve no longer loops back to zero (end-of-curve marker),
    "Tool Connected" showed No while working, timers cancelled on exit.

v6:
  * Collapsible sidebar: the menu button (top left) opens and closes it with
    a short animation; the choice is remembered. Closed, it shows icons only.
  * Every text passes the WCAG contrast check in Light and Dark (separate
    "fill" and "text" colours; tests/contrast_audit.py checks it).
  * Scanning without Enter: a scan is taken as soon as the scanner stops
    typing, a new scan replaces the old one, the same part scanned again
    keeps its log, scanners that end with Tab work too.
  * Fixes: closed-sidebar icons were squeezed to slivers; the scan field's
    bottom border vanished below 100 % scaling; port box cut "54003";
    the two record counters on the Data Log page disagreed for a second;
    CSV auto-save switched on after connecting never opened a file; Reset
    counters now asks first; Clear table also clears Recent results; logs
    and XML files go next to the app, not the current folder; icons broke
    when a second window was opened; leftover timers on exit.
```
