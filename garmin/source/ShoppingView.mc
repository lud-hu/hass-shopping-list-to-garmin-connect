import Toybox.Graphics;
import Toybox.Math;
import Toybox.WatchUi;

module ShoppingText {
    // Fit the WHOLE font/row rectangle inside an inset circle, not just its baseline.
    function bandWidth(w, h, top, height) {
        var rx = w / 2.0 - 12;
        var ry = h / 2.0 - 12;
        var above = top - h / 2.0;
        var below = top + height - h / 2.0;
        if (above < 0) { above = -above; }
        if (below < 0) { below = -below; }
        var dy = above > below ? above : below;
        if (dy >= ry) { return 0; }
        return (rx * Math.sqrt(1 - dy * dy / (ry * ry))).toNumber() * 2;
    }

    // Prefer word boundaries; hard-wrap only names with no fitting space.
    function lines(dc, value, font, width) {
        var result = [];
        var line = "";
        for (var i = 0; i < value.length(); i++) {
            var ch = value.substring(i, i+1);
            if (ch.equals("\n")) { result.add(line); line = ""; continue; }
            if (dc.getTextWidthInPixels(line + ch, font) > width && line.length() > 0) {
                var space = null;
                for (var j = 1; j < line.length(); j++) {
                    if (line.substring(j, j+1).equals(" ")) { space = j; }
                }
                if (space != null && !ch.equals(" ")) {
                    result.add(line.substring(0, space));
                    line = line.substring(space+1, line.length());
                } else {
                    result.add(line);
                    line = "";
                }
            }
            if (line.length() == 0 && ch.equals(" ")) { continue; }
            line += ch;
        }
        if (line.length() > 0 || result.size() == 0) { result.add(line); }
        return result;
    }

    function clipped(dc, value, font, width) {
        if (dc.getTextWidthInPixels(value, font) <= width) { return value; }
        if (dc.getTextWidthInPixels("...", font) > width) { return ""; }
        var end = value.length();
        while (end > 0 && dc.getTextWidthInPixels(value.substring(0, end) + "...", font) > width) { end--; }
        return value.substring(0, end) + "...";
    }

    function centered(dc, top, font, value) {
        var width = bandWidth(dc.getWidth(), dc.getHeight(), top, Graphics.getFontHeight(font));
        dc.drawText(dc.getWidth()/2, top, font, clipped(dc, value, font, width), Graphics.TEXT_JUSTIFY_CENTER);
    }
}

class ShoppingView extends WatchUi.View {
    var engine;
    function initialize(owner) { View.initialize(); engine = owner; }
    function onShow() { engine.start(); }
    function onHide() { engine.stop(); }

    function focus(items) {
        if (items.size() == 0) { engine.selected = 0; engine.selectedUid = null; return; }
        if (engine.selectedUid != null) {
            for (var i = 0; i < items.size(); i++) {
                if (items[i]["uid"].equals(engine.selectedUid)) { engine.selected = i; break; }
            }
        }
        if (engine.selected >= items.size()) { engine.selected = items.size()-1; }
        engine.selectedUid = items[engine.selected]["uid"];
    }

    function onUpdate(dc) {
        render(dc);
    }

    function render(dc) {
        var w = dc.getWidth();
        var h = dc.getHeight();
        var font = Graphics.FONT_SMALL;
        var lineHeight = Graphics.getFontHeight(font);
        var items = engine.visibleItems();
        focus(items);
        var stopped = engine.storageBroken || engine.blockedSetup || (engine.queue != null && engine.queue["halt"] != null);
        var stale = engine.failures > 0 || (engine.cache != null && engine.now() - engine.cache["readAt"] >= 40);
        dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_BLACK);
        dc.clear();
        if (items.size() == 0) {
            var title = engine.cache == null ? "List not loaded" : "No open items";
            if (engine.cache == null && stopped) {
                title = engine.storageBroken ? "Storage error" : (engine.blockedSetup ? "Setup required" : "Sync stopped");
            }
            var detail = engine.cache == null ? (engine.blockedSetup ? "Configure app settings" : "Check sync status in menu") : "All items completed";
            if (engine.cache != null && (stale || stopped)) { detail = "Saved list - check sync"; }
            var top = (h * 0.34).toNumber();
            dc.setColor(stopped ? 0xff8585 : Graphics.COLOR_WHITE, Graphics.COLOR_BLACK);
            ShoppingText.centered(dc, top, font, title);
            dc.setColor(0xaaaaaa, Graphics.COLOR_BLACK);
            ShoppingText.centered(dc, top + lineHeight + 10, Graphics.FONT_XTINY, detail);
            ShoppingText.centered(dc, h - 50 - Graphics.getFontHeight(Graphics.FONT_XTINY), Graphics.FONT_XTINY, "Hold UP: menu");
            return;
        }

        // A headerless scrolling list, like Garmin's activity picker.
        var rowHeight = lineHeight + 18;
        var rows = ((h - 48) / rowHeight).toNumber();
        if (rows < 1) { rows = 1; }
        if (rows > items.size()) { rows = items.size(); }
        var first = engine.selected - (rows / 2).toNumber();
        if (first < 0) { first = 0; }
        if (first + rows > items.size()) { first = items.size() - rows; }
        var bodyTop = (h - rows * rowHeight) / 2;
        // Share columns across all rows; only their available right edge varies.
        var columnWidth = ShoppingText.bandWidth(w, h, bodyTop + 9, (rows-1) * rowHeight + lineHeight);
        var left = (w - columnWidth) / 2;
        var textX = left + 38;
        for (var row = 0; row < rows; row++) {
            var index = first + row;
            var item = items[index];
            var y = bodyTop + row * rowHeight;
            var textY = y + 9;
            var active = index == engine.selected;
            var bg = active ? 0x173b34 : Graphics.COLOR_BLACK;
            if (active) {
                dc.setColor(bg, bg);
                // Only the background intentionally extends to the circular edge.
                dc.fillRectangle(0, y, w, rowHeight);
            }
            var rowWidth = ShoppingText.bandWidth(w, h, textY, lineHeight);
            var right = (w + rowWidth) / 2;
            var marker = active && stopped ? "!" : (active && stale ? "~" : "");
            var textWidth = right - textX - 6 - (marker.length() > 0 ? 24 : 0);
            dc.setColor(engine.pending(item["uid"]) ? 0xffc857 : 0x51dfb1, bg);
            var boxY = textY + (lineHeight - 20) / 2;
            dc.drawRectangle(left+4, boxY, 20, 20);
            if (engine.pending(item["uid"])) {
                dc.drawLine(left+7, boxY+9, left+13, boxY+15);
                dc.drawLine(left+13, boxY+15, left+21, boxY+4);
            }
            dc.setColor(Graphics.COLOR_WHITE, bg);
            dc.drawText(textX, textY, font, ShoppingText.clipped(dc, item["summary"], font, textWidth), Graphics.TEXT_JUSTIFY_LEFT);
            if (marker.length() > 0) {
                dc.setColor(stopped ? 0xff8585 : 0xffc857, bg);
                dc.drawText(right-12, textY+(lineHeight-Graphics.getFontHeight(Graphics.FONT_XTINY))/2,
                    Graphics.FONT_XTINY, marker, Graphics.TEXT_JUSTIFY_CENTER);
            }
        }
    }
}

class ShoppingDelegate extends WatchUi.BehaviorDelegate {
    var engine;
    function initialize(owner) { BehaviorDelegate.initialize(); engine = owner; }
    function move(delta) {
        var items = engine.visibleItems();
        if (items.size() > 0) {
            engine.selected = (engine.selected + delta + items.size()) % items.size();
            engine.selectedUid = items[engine.selected]["uid"];
        }
        WatchUi.requestUpdate();
        return true;
    }
    function onNextPage() { return move(1); }
    function onPreviousPage() { return move(-1); }
    function onSelect() {
        var item = engine.selectedItem();
        if (item != null) { engine.complete(item["uid"]); }
        return true;
    }
    function onBack() { WatchUi.popView(WatchUi.SLIDE_IMMEDIATE); return true; }
    function onMenu() {
        var title = engine.cache == null ? "Shopping List" : engine.cache["data"]["title"];
        var menu = new WatchUi.Menu2({:title => title});
        menu.addItem(new WatchUi.MenuItem("Refresh", "Read server now", :refresh, {}));
        menu.addItem(new WatchUi.MenuItem("Item details", "Full selected title", :detail, {}));
        menu.addItem(new WatchUi.MenuItem("Sync status", "Full status / errors", :status, {}));
        menu.addItem(new WatchUi.MenuItem("Confirm old operations", "Review before sending", :old, {}));
        menu.addItem(new WatchUi.MenuItem("Retry stopped sync", "After fixing server/settings", :retry, {}));
        menu.addItem(new WatchUi.MenuItem("Discard pending queue", "Required for list switch", :discard, {}));
        WatchUi.pushView(menu, new ShoppingMenuDelegate(engine), WatchUi.SLIDE_UP);
        return true;
    }
}

class ShoppingMenuDelegate extends WatchUi.Menu2InputDelegate {
    var engine;
    function initialize(owner) { Menu2InputDelegate.initialize(); engine = owner; }
    function onSelect(item) {
        var id = item.getId();
        if (id == :refresh) {
            // Refresh does not lift a permanent/authentication stop.
            if (engine.queue != null && engine.queue["halt"] == null) { engine.refresh(); }
            WatchUi.popView(WatchUi.SLIDE_DOWN);
        } else if (id == :detail || id == :status) {
            var value = engine.message + "\nPending: " + engine.pendingCount().toString();
            if (engine.cache != null) {
                var age = engine.now() - engine.cache["readAt"];
                if (age < 0) { age = 0; }
                value += "\nCache age: " + (age / 60).toString() + "m";
            } else { value += "\nNo saved list"; }
            if (id == :detail) {
                var selected = engine.selectedItem();
                value = selected == null ? "No item selected" : selected["summary"];
            }
            var detail = new ShoppingDetail(value);
            WatchUi.pushView(detail, new DetailDelegate(detail), WatchUi.SLIDE_UP);
        } else {
            var title = "Retry stopped sync?";
            var subtitle = "Queue will be preserved";
            if (id == :old) { title = "Send old pending work?"; subtitle = "May complete reopened items"; }
            if (id == :discard) { title = "Discard ALL pending work?"; subtitle = "Cannot undo server completions"; }
            var confirmation = new WatchUi.Menu2({:title => title});
            confirmation.addItem(new WatchUi.MenuItem("Cancel", "Keep queue unchanged", :cancel, {}));
            confirmation.addItem(new WatchUi.MenuItem("Confirm", subtitle, id, {}));
            WatchUi.pushView(confirmation, new ConfirmDelegate(engine), WatchUi.SLIDE_UP);
        }
    }
}

class ConfirmDelegate extends WatchUi.Menu2InputDelegate {
    var engine;
    function initialize(owner) { Menu2InputDelegate.initialize(); engine = owner; }
    function onSelect(item) {
        var id = item.getId();
        if (id == :old) { engine.confirmOld(); }
        if (id == :discard) { engine.discard(); }
        if (id == :retry) { engine.refresh(); }
        WatchUi.popView(WatchUi.SLIDE_DOWN);
        if (id != :cancel) { WatchUi.popView(WatchUi.SLIDE_DOWN); }
    }
}

class ShoppingDetail extends WatchUi.View {
    var value;
    var offset = 0;
    var total = 0;
    var pageSize = 1;
    function initialize(text) { View.initialize(); value = text; }
    function onUpdate(dc) {
        render(dc);
    }
    function render(dc) {
        dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_BLACK);
        dc.clear();
        var font = Graphics.FONT_SMALL;
        var lineHeight = Graphics.getFontHeight(font);
        var footerY = dc.getHeight() - 50 - Graphics.getFontHeight(Graphics.FONT_XTINY);
        var titleY = (dc.getHeight() * 0.09).toNumber();
        var top = titleY + lineHeight + 12;
        var bottom = footerY - 12;
        var width = ShoppingText.bandWidth(dc.getWidth(), dc.getHeight(), top, bottom - top);
        var wrapped = ShoppingText.lines(dc, value, font, width);
        total = wrapped.size();
        pageSize = ((bottom - top + 6) / (lineHeight + 6)).toNumber();
        if (pageSize < 1) { pageSize = 1; }
        if (offset + pageSize > total) { offset = total > pageSize ? total - pageSize : 0; }
        for (var i = 0; i < pageSize && offset+i < total; i++) {
            ShoppingText.centered(dc, top+i*(lineHeight+6), font, wrapped[offset+i]);
        }
        dc.setColor(0x51dfb1, Graphics.COLOR_BLACK);
        ShoppingText.centered(dc, titleY, font, "Details");
        ShoppingText.centered(dc, footerY, Graphics.FONT_XTINY, "UP/DOWN");
    }
}

class DetailDelegate extends WatchUi.BehaviorDelegate {
    var view;
    function initialize(detail) { BehaviorDelegate.initialize(); view = detail; }
    function onNextPage() {
        if (view.offset + view.pageSize < view.total) { view.offset += 1; }
        WatchUi.requestUpdate(); return true;
    }
    function onPreviousPage() {
        if (view.offset > 0) { view.offset -= 1; }
        WatchUi.requestUpdate(); return true;
    }
    function onBack() { WatchUi.popView(WatchUi.SLIDE_DOWN); return true; }
}
