import Toybox.Graphics;
import Toybox.System;
import Toybox.Test;
import Toybox.WatchUi;

// Measure real device fonts while recording the production view's draw calls.
class LayoutDc {
    var bitmap;
    var metrics;
    var text = [];
    var cards = 0;
    var boxes = 0;
    var boxLefts = [];
    var ticks = 0;
    var log;
    var width;
    var height;
    function initialize(logger) {
        log = logger;
        var screen = System.getDeviceSettings();
        width = screen.screenWidth;
        height = screen.screenHeight;
        bitmap = Graphics.createBufferedBitmap({:width => 1, :height => 1,
            :palette => [Graphics.COLOR_BLACK, Graphics.COLOR_WHITE]});
        metrics = bitmap.get().getDc();
    }
    function getWidth() { return width; }
    function getHeight() { return height; }
    function getTextWidthInPixels(value, font) { return metrics.getTextWidthInPixels(value, font); }
    function setColor(foreground, background) {}
    function clear() { text = []; cards = 0; boxes = 0; boxLefts = []; ticks = 0; }
    function point(x, y) {
        var dx = (x - width / 2.0) / (width / 2.0 - 8);
        var dy = (y - height / 2.0) / (height / 2.0 - 8);
        Test.assert(dx * dx + dy * dy <= 1);
    }
    function box(x, y, width, height) {
        point(x, y);
        point(x+width, y);
        point(x, y+height);
        point(x+width, y+height);
    }
    function fillRoundedRectangle(x, y, width, height, radius) {
        cards += 1;
        box(x, y, width, height);
    }
    function fillRectangle(x, y, width, height) {
        cards += 1;
        Test.assert(x >= 0 && y >= 0 && x+width <= getWidth() && y+height <= getHeight());
    }
    function drawRectangle(x, y, width, height) { boxes += 1; boxLefts.add(x); box(x, y, width, height); }
    function drawLine(x1, y1, x2, y2) { ticks += 1; point(x1, y1); point(x2, y2); }
    function drawText(x, y, font, value, justify) {
        var width = getTextWidthInPixels(value, font);
        var height = Graphics.getFontHeight(font);
        var left = justify == Graphics.TEXT_JUSTIFY_CENTER ? x - width/2.0 : x;
        log.debug(value + " @ " + left + "," + y + " " + width + "x" + height);
        box(left, y, width, height);
        for (var i = 0; i < text.size(); i++) {
            var old = text[i];
            var intersects = left < old["right"] && left+width > old["left"] &&
                y < old["bottom"] && y+height > old["top"];
            Test.assert(!intersects);
        }
        text.add({"value" => value, "left" => left, "right" => left+width,
            "top" => y, "bottom" => y+height});
    }
    function contains(value) {
        for (var i = 0; i < text.size(); i++) {
            if (text[i]["value"].equals(value)) { return true; }
        }
        return false;
    }
    function assertAlignedRows() {
        for (var i = 1; i < boxes; i++) {
            Test.assertEqual(boxLefts[i], boxLefts[0]);
            Test.assertEqual(text[i]["left"], text[0]["left"]);
        }
    }
}

(:test)
function setupLayoutFitsRoundScreen(logger) {
    var engine = new TestSyncEngine();
    engine.config = null;
    engine.queue = null;
    engine.blockedSetup = true;
    engine.message = "Settings need HTTPS origin, key ID and binding ID";
    var dc = new LayoutDc(logger);
    new ShoppingView(engine).render(dc);
    Test.assert(dc.contains("Setup required"));
    Test.assert(dc.contains("Hold UP: menu"));
    return true;
}

(:test)
function listAndErrorLayoutFitsRoundScreen(logger) {
    var engine = new TestSyncEngine();
    var data = engine.list("needs_action");
    data["title"] = "A very long household shopping list title that must not cross the screen edge";
    data["items"] = [];
    for (var i = 0; i < 100; i++) {
        data["items"].add({"uid" => "item-" + i, "summary" =>
            "Long product name with several words and a verylongunbrokentitleending",
            "status" => "needs_action"});
    }
    engine.cache = {"data" => data, "readAt" => engine.clock - 120};
    engine.queue["ops"].add({"uid" => "item-99"});
    engine.selected = 99;
    engine.selectedUid = "item-99";
    engine.failures = 3;
    engine.message = "Binding or operation conflict (409). Queue kept. Review full status in the menu.";
    engine.queue["halt"] = engine.message;
    var dc = new LayoutDc(logger);
    new ShoppingView(engine).render(dc);
    Test.assertEqual(dc.cards, 1);
    Test.assert(dc.boxes >= 4);
    Test.assertEqual(dc.text.size(), dc.boxes + 1);
    dc.assertAlignedRows();
    Test.assert(dc.contains("!"));
    Test.assertEqual(engine.selectedUid, "item-99");
    return true;
}

(:test)
function emptyListLayoutFitsRoundScreen(logger) {
    var engine = new TestSyncEngine();
    var data = engine.list("completed");
    data["items"] = [];
    engine.cache = {"data" => data, "readAt" => engine.clock};
    engine.message = "Synced";
    var dc = new LayoutDc(logger);
    new ShoppingView(engine).render(dc);
    Test.assert(dc.contains("No open items"));
    Test.assert(dc.contains("All items completed"));
    return true;
}

(:test)
function statusLayoutAndScrollFitRoundScreen(logger) {
    var value = "";
    for (var i = 0; i < 60; i++) { value += "Long product title "; }
    var detail = new ShoppingStatusView(value);
    var dc = new LayoutDc(logger);
    detail.render(dc);
    Test.assert(detail.pageSize > 0);
    Test.assert(detail.total > detail.pageSize);
    Test.assert(dc.contains("UP/DOWN"));
    Test.assert(dc.contains("Sync status"));
    var delegate = new StatusDelegate(detail);
    for (var row = 0; row < detail.total; row++) { delegate.onNextPage(); }
    detail.render(dc);
    Test.assertEqual(detail.offset + detail.pageSize, detail.total);
    delegate.onPreviousPage();
    detail.render(dc);
    Test.assertEqual(detail.offset + detail.pageSize, detail.total - 1);
    return true;
}

(:test)
function menuHasOnlyRequiredActionsAndNewAppName(logger) {
    Test.assertEqual(WatchUi.loadResource(Rez.Strings.AppName), "Hass Shopping List");
    var engine = new TestSyncEngine();
    var menu = new ShoppingDelegate(engine).createMenu();
    var expected = [:refresh, :status, :old, :retry, :discard];
    Test.assertEqual(menu.findItemById(:detail), -1);
    for (var i = 0; i < expected.size(); i++) {
        Test.assertEqual(menu.getItem(i).getId(), expected[i]);
    }
    Test.assert(menu.getItem(expected.size()) == null);
    return true;
}

(:test)
function wrappingRespectsWordsAndLongTokens(logger) {
    var dc = new LayoutDc(logger);
    var font = Graphics.FONT_XTINY;
    var width = dc.getTextWidthInPixels("HTTPS origin", font);
    var words = ShoppingText.lines(dc, "HTTPS origin key ID", font, width);
    Test.assertEqual(words[0], "HTTPS origin");
    Test.assertEqual(words[1], "key ID");
    var token = "abcdefghijklmnopqrstuvwxyzabcdefghijklmnopqrstuvwxyz";
    var pieces = ShoppingText.lines(dc, token, font, width);
    var restored = "";
    for (var i = 0; i < pieces.size(); i++) {
        Test.assert(dc.getTextWidthInPixels(pieces[i], font) <= width);
        restored += pieces[i];
    }
    Test.assertEqual(restored, token);
    return true;
}

(:test)
function fullScreenListStartTicksSelectedItem(logger) {
    var engine = new TestSyncEngine();
    var data = engine.list("needs_action");
    data["items"] = [];
    var names = ["Milk", "Bread", "Eggs", "Apples", "Rice", "Coffee", "Oats"];
    for (var i = 0; i < names.size(); i++) {
        data["items"].add({"uid" => "item-" + i, "summary" => names[i], "status" => "needs_action"});
    }
    engine.cache = {"data" => data, "readAt" => engine.clock};
    engine.selected = 2;
    engine.selectedUid = "item-2";
    var dc = new LayoutDc(logger);
    var view = new ShoppingView(engine);
    view.render(dc);
    Test.assert(dc.boxes >= 4);
    Test.assertEqual(dc.text.size(), dc.boxes);
    dc.assertAlignedRows();
    Test.assert(dc.contains("Eggs"));
    Test.assert(!dc.contains("Shopping List"));
    Test.assert(!dc.contains("Hold UP: menu"));
    var delegate = new ShoppingDelegate(engine);
    delegate.onSelect();
    Test.assertEqual(engine.queue["ops"][0]["uid"], "item-2");
    Test.assertEqual(engine.pendingCount(), 1);
    view.render(dc);
    Test.assertEqual(engine.pendingCount(), 1);
    Test.assertEqual(dc.ticks, 2);
    delegate.onSelect();
    Test.assertEqual(engine.pendingCount(), 1);
    delegate.onNextPage();
    view.render(dc);
    Test.assertEqual(engine.selectedUid, "item-3");
    dc.assertAlignedRows();
    Test.assert(dc.contains("Coffee"));
    engine.clock += 60;
    view.render(dc);
    Test.assert(dc.contains("~"));
    return true;
}
