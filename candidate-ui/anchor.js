// Application geometry is read-only. Only our authorized input panel can move.
var tracked = null;
function report() {
    var w = workspace.activeWindow;
    var g = w ? w.bufferGeometry : null;
    callDBus("__DESTINATION__", "/org/natsc/CandidatePanel", "org.natsc.CandidatePanel",
             "ActiveWindow", JSON.stringify(g ? {x:g.x, y:g.y, width:g.width, height:g.height,
                                                id:String(w.internalId)} : null));
}
function attach() {
    if (tracked && tracked.bufferGeometryChanged) {
        try {
            tracked.bufferGeometryChanged.disconnect(report);
        } catch (e) {}
    }
    tracked = workspace.activeWindow;
    if (tracked && tracked.bufferGeometryChanged) {
        tracked.bufferGeometryChanged.connect(report);
    }
    report();
}
workspace.windowActivated.connect(attach);
attach();

// Native Wayland placement belongs to KWin; do not rewrite input-panel geometry.
