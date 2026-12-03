// KWin placement must remain untouched; only active-window geometry is reported.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
class Signal {
    callbacks = new Set();
    connect = f => this.callbacks.add(f);
    disconnect = f => this.callbacks.delete(f);
    emit() { for (const f of [...this.callbacks]) f(); }
}
function window(id) {
    return {internalId:id, bufferGeometry:{x:20,y:30,width:800,height:600},
            bufferGeometryChanged:new Signal()};
}
const first = window('first'), second = window('second'), calls = [];
const workspace = {activeWindow:first, windowActivated:new Signal()};
// No panel access, geometry setters, timers or placement APIs are available.
vm.runInNewContext(fs.readFileSync('candidate-ui/anchor.js', 'utf8'), {
    workspace, callDBus:(...args)=>calls.push(args)
});
function last() {
    const args = calls.at(-1);
    assert.equal(args[3], 'ActiveWindow');
    return JSON.parse(args[4]);
}
assert.deepEqual(last(), {...first.bufferGeometry,id:'first'});
first.bufferGeometry.x = 100;
first.bufferGeometryChanged.emit();
assert.equal(last().x, 100);
workspace.activeWindow = second;
workspace.windowActivated.emit();
assert.equal(last().id, 'second');
assert.equal(first.bufferGeometryChanged.callbacks.size, 0);
const count = calls.length;
first.bufferGeometryChanged.emit();
assert.equal(calls.length, count);
workspace.activeWindow = null;
workspace.windowActivated.emit();
assert.equal(last(), null);
assert.equal(second.bufferGeometryChanged.callbacks.size, 0);
// Destroyed Qt 6 QJSEngine window wrapper: truthy object whose signal became undefined.
const destroyed = window('destroyed');
workspace.activeWindow = destroyed;
workspace.windowActivated.emit();
assert.equal(last().id, 'destroyed');
destroyed.bufferGeometryChanged = undefined;
workspace.activeWindow = first;
workspace.windowActivated.emit();
assert.equal(last().id, 'first');
// Transient wrapper where disconnect throws or activeWindow has no signal.
const throwing = {
    internalId: 'throwing',
    bufferGeometry: {x: 1, y: 2, width: 300, height: 200},
    bufferGeometryChanged: {
        connect() {},
        disconnect() { throw new Error('Object destroyed'); }
    }
};
workspace.activeWindow = throwing;
workspace.windowActivated.emit();
assert.equal(last().id, 'throwing');
workspace.activeWindow = {internalId: 'nosig', bufferGeometry: {x: 5, y: 6, width: 400, height: 300}};
workspace.windowActivated.emit();
assert.equal(last().id, 'nosig');
assert.ok(calls.every(args=>args[3] === 'ActiveWindow'));
console.log('PASS read-only KWin reporting; native placement untouched');
