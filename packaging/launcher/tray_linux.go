package main

import (
	"bytes"
	"context"
	"image"
	"image/color"
	"image/png"
	"io"
	"os"
	"path/filepath"
	"sync"
	"time"

	"github.com/godbus/dbus/v5"
	"github.com/godbus/dbus/v5/introspect"
	"github.com/godbus/dbus/v5/prop"
)

const (
	itemInterface = "org.kde.StatusNotifierItem"
	menuInterface = "com.canonical.dbusmenu"
	watcher       = "org.kde.StatusNotifierWatcher"
	itemPath      = dbus.ObjectPath("/StatusNotifierItem")
	menuPath      = dbus.ObjectPath("/StatusNotifierMenu")
	watcherPath   = dbus.ObjectPath("/StatusNotifierWatcher")
)

type notifierPixmap struct {
	Width, Height int32
	ARGB          []byte
}

type notifierTooltip struct {
	Icon   string
	Pixmap []notifierPixmap
	Title  string
	Text   string
}

type notifierItem struct{ model *trayModel }

func (item notifierItem) Activate(x, y int32) *dbus.Error {
	item.model.click(trayOpen)
	return nil
}

type menuLayout struct {
	ID         int32
	Properties map[string]dbus.Variant
	Children   []dbus.Variant
}

type menuPropertyGroup struct {
	ID         int32
	Properties map[string]dbus.Variant
}

type notifierMenu struct {
	model    *trayModel
	mu       sync.RWMutex
	view     traySnapshot
	revision uint32
}

func menuProperties(view traySnapshot, id int32, names []string) map[string]dbus.Variant {
	values := make(map[string]dbus.Variant)
	if id == 0 {
		values["children-display"] = dbus.MakeVariant("submenu")
	} else if id >= int32(trayOpen) && id <= int32(trayStop) {
		entry := view.entries()[id-1]
		values["label"] = dbus.MakeVariant(entry.label)
		values["enabled"] = dbus.MakeVariant(entry.enabled)
		values["visible"] = dbus.MakeVariant(true)
		if id == int32(trayAutostart) {
			values["toggle-type"] = dbus.MakeVariant("checkmark")
			var checked int32
			if view.startup {
				checked = 1
			}
			values["toggle-state"] = dbus.MakeVariant(checked)
		}
	}
	if len(names) == 0 {
		return values
	}
	selected := make(map[string]dbus.Variant)
	for _, name := range names {
		if value, ok := values[name]; ok {
			selected[name] = value
		}
	}
	return selected
}

func invalidMenuItem() *dbus.Error {
	return dbus.NewError("com.canonical.dbusmenu.Error.InvalidMenuItem", []any{"Unknown menu item"})
}

func leafLayout(view traySnapshot, id int32, names []string) menuLayout {
	return menuLayout{id, menuProperties(view, id, names), []dbus.Variant{}}
}

func (menu *notifierMenu) GetLayout(parent, depth int32, names []string) (uint32, menuLayout, *dbus.Error) {
	menu.mu.RLock()
	defer menu.mu.RUnlock()
	if parent < 0 || parent > int32(trayStop) {
		return 0, menuLayout{}, invalidMenuItem()
	}
	layout := leafLayout(menu.view, parent, names)
	if parent == 0 && depth != 0 {
		for id := int32(trayOpen); id <= int32(trayStop); id++ {
			layout.Children = append(layout.Children, dbus.MakeVariant(leafLayout(menu.view, id, names)))
		}
	}
	return menu.revision, layout, nil
}

func (menu *notifierMenu) GetGroupProperties(ids []int32, names []string) ([]menuPropertyGroup, *dbus.Error) {
	menu.mu.RLock()
	defer menu.mu.RUnlock()
	if len(ids) == 0 {
		ids = []int32{0, 1, 2, 3, 4, 5}
	}
	groups := make([]menuPropertyGroup, 0, len(ids))
	for _, id := range ids {
		if id >= 0 && id <= int32(trayStop) {
			groups = append(groups, menuPropertyGroup{id, menuProperties(menu.view, id, names)})
		}
	}
	return groups, nil
}

func (menu *notifierMenu) GetProperty(id int32, name string) (dbus.Variant, *dbus.Error) {
	menu.mu.RLock()
	defer menu.mu.RUnlock()
	if value, ok := menuProperties(menu.view, id, []string{name})[name]; ok {
		return value, nil
	}
	return dbus.Variant{}, invalidMenuItem()
}

func (menu *notifierMenu) Event(id int32, event string, data dbus.Variant, timestamp uint32) *dbus.Error {
	if id < 0 || id > int32(trayStop) {
		return invalidMenuItem()
	}
	if event == "clicked" {
		menu.model.click(trayAction(id))
	}
	return nil
}

type menuEvent struct {
	ID        int32
	Name      string
	Data      dbus.Variant
	Timestamp uint32
}

func (menu *notifierMenu) EventGroup(events []menuEvent) ([]int32, *dbus.Error) {
	rejected := []int32{}
	for _, event := range events {
		if menu.Event(event.ID, event.Name, event.Data, event.Timestamp) != nil {
			rejected = append(rejected, event.ID)
		}
	}
	return rejected, nil
}

func (menu *notifierMenu) AboutToShow(id int32) (bool, *dbus.Error) {
	if id < 0 || id > int32(trayStop) {
		return false, invalidMenuItem()
	}
	return false, nil
}

func (menu *notifierMenu) AboutToShowGroup(ids []int32) ([]int32, []int32, *dbus.Error) {
	rejected := []int32{}
	for _, id := range ids {
		if _, err := menu.AboutToShow(id); err != nil {
			rejected = append(rejected, id)
		}
	}
	return []int32{}, rejected, nil
}

func startTray(root string, model *trayModel, log *launcherLog) func() {
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() {
		defer close(done)
		linuxTray(ctx, root, model, log)
	}()
	return func() {
		cancel()
		<-done
	}
}

func linuxTray(ctx context.Context, root string, model *trayModel, log *launcherLog) {
	const unavailable = "系统托盘不可用，服务将在后台运行。"
	if !graphicalSession() || os.Getenv("DBUS_SESSION_BUS_ADDRESS") == "" {
		log.event(unavailable)
		return
	}
	conn, err := dbus.ConnectSessionBus(dbus.WithContext(ctx))
	if err != nil {
		log.event(unavailable)
		return
	}
	defer conn.Close()

	item := notifierItem{model}
	menu := &notifierMenu{model: model, view: model.snapshot(), revision: 1}
	pixmap := []notifierPixmap{trayPixmap(root)}
	itemProps := prop.Map{itemInterface: {
		"Category":      {Value: "ApplicationStatus"},
		"Id":            {Value: "curio"},
		"Title":         {Value: "Curio"},
		"Status":        {Value: "Active"},
		"IconPixmap":    {Value: pixmap},
		"ToolTip":       {Value: notifierTooltip{"", pixmap, menu.view.tooltip(), ""}},
		"ItemIsMenu":    {Value: false},
		"Menu":          {Value: menuPath},
		"IconName":      {Value: ""},
		"WindowId":      {Value: uint32(0)},
		"IconThemePath": {Value: ""},
	}}
	menuProps := prop.Map{menuInterface: {
		"Version":       {Value: uint32(4)},
		"TextDirection": {Value: "ltr"},
		"Status":        {Value: "normal"},
		"IconThemePath": {Value: []string{}},
	}}
	props, err := exportTrayObject(conn, item, itemPath, itemInterface, itemProps, []introspect.Signal{
		{Name: "NewToolTip"},
	})
	if err != nil {
		log.event(unavailable)
		return
	}
	_, err = exportTrayObject(conn, menu, menuPath, menuInterface, menuProps, []introspect.Signal{
		{Name: "LayoutUpdated", Args: []introspect.Arg{{Name: "revision", Type: "u"}, {Name: "parent", Type: "i"}}},
	})
	if err != nil {
		log.event(unavailable)
		return
	}
	changes := make(chan *dbus.Signal, 8)
	conn.Signal(changes)
	defer conn.RemoveSignal(changes)

	setup, cancel := context.WithTimeout(ctx, 2*time.Second)
	err = conn.AddMatchSignalContext(setup, dbus.WithMatchSender("org.freedesktop.DBus"),
		dbus.WithMatchInterface("org.freedesktop.DBus"), dbus.WithMatchMember("NameOwnerChanged"),
		dbus.WithMatchArg(0, watcher))
	cancel()
	if err != nil {
		log.event(unavailable)
		return
	}
	register := func() bool {
		timeout, cancel := context.WithTimeout(ctx, 2*time.Second)
		defer cancel()
		return conn.Object(watcher, watcherPath).
			CallWithContext(timeout, watcher+".RegisterStatusNotifierItem", dbus.FlagNoAutoStart, string(itemPath)).Err == nil
	}
	if !register() {
		log.event(unavailable)
	} else {
		timeout, cancel := context.WithTimeout(ctx, 2*time.Second)
		var host dbus.Variant
		err := conn.Object(watcher, watcherPath).CallWithContext(timeout, "org.freedesktop.DBus.Properties.Get",
			dbus.FlagNoAutoStart, watcher, "IsStatusNotifierHostRegistered").Store(&host)
		cancel()
		if active, ok := host.Value().(bool); err == nil && ok && !active {
			log.event(unavailable)
		}
	}
	for {
		select {
		case <-ctx.Done():
			return
		case <-conn.Context().Done():
			return
		case signal := <-changes:
			if signal != nil && signal.Name == "org.freedesktop.DBus.NameOwnerChanged" &&
				len(signal.Body) == 3 && signal.Body[0] == watcher && signal.Body[2] != "" {
				register()
			}
		case <-model.changes:
			view := model.snapshot()
			menu.mu.Lock()
			menu.view = view
			menu.revision++
			revision := menu.revision
			menu.mu.Unlock()
			props.SetMust(itemInterface, "ToolTip", notifierTooltip{"", pixmap, view.tooltip(), ""})
			_ = conn.Emit(itemPath, itemInterface+".NewToolTip")
			_ = conn.Emit(menuPath, menuInterface+".LayoutUpdated", revision, int32(0))
		}
	}
}

func exportTrayObject(conn *dbus.Conn, object any, path dbus.ObjectPath, name string, properties prop.Map, signals []introspect.Signal) (*prop.Properties, error) {
	if err := conn.Export(object, path, name); err != nil {
		return nil, err
	}
	props, err := prop.Export(conn, path, properties)
	if err != nil {
		return nil, err
	}
	node := &introspect.Node{Interfaces: []introspect.Interface{
		introspect.IntrospectData,
		prop.IntrospectData,
		{Name: name, Methods: introspect.Methods(object), Properties: props.Introspection(name), Signals: signals},
	}}
	return props, conn.Export(introspect.NewIntrospectable(node), path, "org.freedesktop.DBus.Introspectable")
}

func trayPixmap(root string) notifierPixmap {
	var icon image.Image
	path := filepath.Join(root, "assets", "curio.png")
	if checkPath(path, true) == nil {
		if file, err := openRegular(path, os.O_RDONLY); err == nil {
			config, err := png.DecodeConfig(io.LimitReader(file, 2<<20))
			if err == nil && config.Width <= 512 && config.Height <= 512 {
				if _, err = file.Seek(0, io.SeekStart); err == nil {
					icon, _ = png.Decode(io.LimitReader(file, 2<<20))
				}
			}
			file.Close()
		}
	}
	if icon == nil {
		icon, _ = png.Decode(bytes.NewReader(defaultIcon))
	}
	bounds := icon.Bounds()
	pixmap := notifierPixmap{int32(bounds.Dx()), int32(bounds.Dy()), make([]byte, 0, bounds.Dx()*bounds.Dy()*4)}
	for y := bounds.Min.Y; y < bounds.Max.Y; y++ {
		for x := bounds.Min.X; x < bounds.Max.X; x++ {
			pixel := color.NRGBAModel.Convert(icon.At(x, y)).(color.NRGBA)
			pixmap.ARGB = append(pixmap.ARGB, pixel.A, pixel.R, pixel.G, pixel.B)
		}
	}
	return pixmap
}
