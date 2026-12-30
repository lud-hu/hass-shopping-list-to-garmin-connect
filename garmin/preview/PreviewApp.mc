import Toybox.Application;
import Toybox.WatchUi;

// Separate simulator app: fake items, memory-only state, no networking permission.
class PreviewEngine {
    var cache;
    var queue = {"ops" => [], "halt" => null};
    var selected = 2;
    var selectedUid = "preview-2";
    var storageBroken = false;
    var blockedSetup = false;
    var failures = 0;
    var message = "Preview only. No Home Assistant connection.";
    function initialize() {
        var items = [];
        var names = ["Milk", "Bread", "Eggs", "Apples", "Rice", "Coffee", "Oats", "Pasta", "Tomatoes"];
        for (var i = 0; i < names.size(); i++) {
            items.add({"uid" => "preview-" + i, "summary" => names[i], "status" => "needs_action"});
        }
        cache = {"readAt" => now(), "data" => {"api_version" => 1, "binding_id" => "preview", "title" => "Preview list", "items" => items}};
    }
    function now() { return 200000; }
    function start() {}
    function stop() {}
    function refresh() {}
    function confirmOld() {}
    function pendingCount() { return queue["ops"].size(); }
    function visibleItems() { return cache["data"]["items"]; }
    function pending(uid) {
        for (var i = 0; i < queue["ops"].size(); i++) {
            if (queue["ops"][i].equals(uid)) { return true; }
        }
        return false;
    }
    function selectedItem() {
        var items = visibleItems();
        for (var i = 0; i < items.size(); i++) {
            if (items[i]["uid"].equals(selectedUid)) { return items[i]; }
        }
        return null;
    }
    function complete(uid) {
        if (!pending(uid)) { queue["ops"].add(uid); }
        WatchUi.requestUpdate();
    }
    function discard() { queue["ops"] = []; WatchUi.requestUpdate(); }
}

class PreviewApp extends Application.AppBase {
    var engine;
    function initialize() { AppBase.initialize(); }
    function onStart(state) { engine = new PreviewEngine(); }
    function getInitialView() { return [new ShoppingView(engine), new ShoppingDelegate(engine)]; }
    function onStop(state) { engine.stop(); }
}
