/* Run only in a conversion-owned 3dsmaxbatch process. No source scene is saved. */
global M2BJobLog
global M2BJobDialogLog
fn M2BLog text = (format "% | %\n" text localTime to:M2BJobLog; flush M2BJobLog)
fn M2BHandleDialog =
(
    local hwnd = DialogMonitorOPS.GetWindowHandle()
    if hwnd == 0 or hwnd == undefined do return true
    local title = UIAccessor.GetWindowText hwnd
    if title == undefined do title = ""
    if title == "" do return true
    local lowerTitle = toLower title
    local sensitive = (matchPattern lowerTitle pattern:"*security*" or matchPattern lowerTitle pattern:"*license*" or matchPattern lowerTitle pattern:"*activation*" or matchPattern lowerTitle pattern:"*login*")
    local text = ""
    local buttons = #()
    if not sensitive do
    (
        for child in UIAccessor.GetChildWindows hwnd do
        (
            local cls = UIAccessor.GetWindowClassName child
            local caption = UIAccessor.GetWindowText child
            if caption == undefined do caption = ""
            if cls == "Static" do text += caption + " "
            if cls == "Button" do append buttons #(child,caption)
        )
    )
    format "% DIALOG title=[%] message=[%]\n" localTime title (substring text 1 (amin text.count 1800)) to:M2BJobDialogLog
    flush M2BJobDialogLog
    local knownVray = matchPattern lowerTitle pattern:"*v-ray warning*"
    local oldFeaturePrompt = ((findString (toLower text) "automatic subdivs") != undefined or (findString (toLower text) "updated features") != undefined)
    if knownVray and oldFeaturePrompt and not sensitive then
    (
        local pressed = false
        for pair in buttons while not pressed do
        (
            local label = toLower (substituteString pair[2] "&" "")
            if label == "no" or label == "否(n)" or label == "否" do
            (
                format "AUTO_ACTION V-Ray legacy features: NO\n" to:M2BJobDialogLog
                flush M2BJobDialogLog
                UIAccessor.PressButton pair[1]
                pressed = true
            )
        )
    )
    true
)
(
    M2BJobLog = createFile @"@@STAGE_LOG@@"
    M2BJobDialogLog = createFile @"@@DIALOG_LOG@@"
    M2BLog "SCRIPT_BEGIN"
    try
    (
        DialogMonitorOPS.RegisterNotification M2BHandleDialog id:#M2BAutomation
        DialogMonitorOPS.Enabled = true
        M2BLog "LOAD_BEGIN"
        M2BLog ("MAX_VERSION " + ((maxVersion()) as string))
        if not (loadMaxFile @"@@SOURCE@@" quiet:true) do throw "Source scene failed to load"
        M2BLog ("LOADED objects=" + (objects.count as string) + " geometry=" + (geometry.count as string))
        M2BLog "PLUGIN_BEGIN"
        fileIn @"@@PLUGIN@@"
        local ui = globalVars.get #rXMLExport
        if ui == undefined do throw "Plugin interface mismatch: rXMLExport was not registered. Export diagnostic logs to check this plugin variant."
        if (globalVars.get #exportPath) != @"@@BRIDGE@@" do throw "MaxToBlender bridge path does not match config.json"
        M2BLog "PLUGIN_READY"
        select objects
        M2BLog "EXPORT_BEGIN"
        ui.btExpStart.pressed()
        M2BLog "EXPORT_RETURNED"
    )
    catch (M2BLog ("ERROR " + (getCurrentException())))
    try (DialogMonitorOPS.UnRegisterNotification id:#M2BAutomation) catch()
    close M2BJobLog
    close M2BJobDialogLog
)
