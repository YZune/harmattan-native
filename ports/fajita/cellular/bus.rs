// SPDX-License-Identifier: GPL-2.0-or-later
//! Use the original ARM32 libdbus and ContextKit provider ABIs. The Qt
//! property service has its own connection. CSD names share a private one.
use super::{Card, State, Text};
use core::ffi::{CStr, c_char, c_void};
use core::ptr::{null, null_mut};

#[cfg(mobile)]
#[path = "mobile.rs"]
mod mobile;
#[cfg(phone)]
#[path = "phone.rs"]
mod phone;

type Ptr = *mut c_void;
type Str = *const c_char;
type Result<T> = core::result::Result<T, i32>;

const SYSTEM: i32 = 1;
const STRING: i32 = b's' as i32;
const SIM: Text = c"com.nokia.csd.SIM";
const NET: Text = c"com.nokia.csd.CSNet";
const GPRS: Text = c"com.nokia.csd.GPRS";
const SIM_PATH: Text = c"/com/nokia/csd/sim";
const NET_PATH: Text = c"/com/nokia/csd/csnet";
const GPRS_PATH: Text = c"/com/nokia/csd/gprs";
const REG: Text = c"com.nokia.csd.CSNet.NetworkRegistration";
const SIGNAL: Text = c"com.nokia.csd.CSNet.SignalStrength";
const OPERATOR: Text = c"com.nokia.csd.CSNet.NetworkOperator";
const PROPERTIES: Text = c"org.freedesktop.DBus.Properties";
const CONTEXT: Text = c"com.nokia.csd.ContextProvider";

unsafe extern "C" {
    fn dbus_bus_get_private(bus: i32, error: Ptr) -> Ptr;
    fn dbus_bus_request_name(bus: Ptr, name: Str, flags: u32, error: Ptr) -> i32;
    fn dbus_bus_release_name(bus: Ptr, name: Str, error: Ptr) -> i32;
    fn dbus_bus_get_unique_name(bus: Ptr) -> Str;
    fn dbus_connection_set_exit_on_disconnect(bus: Ptr, enable: i32);
    fn dbus_connection_close(bus: Ptr);
    fn dbus_connection_unref(bus: Ptr);
    fn dbus_connection_read_write(bus: Ptr, timeout: i32) -> i32;
    fn dbus_connection_pop_message(bus: Ptr) -> Ptr;
    fn dbus_connection_send(bus: Ptr, message: Ptr, serial: *mut u32) -> i32;
    fn dbus_connection_send_with_reply(
        bus: Ptr,
        message: Ptr,
        pending: *mut Ptr,
        timeout: i32,
    ) -> i32;
    fn dbus_pending_call_block(pending: Ptr);
    fn dbus_pending_call_steal_reply(pending: Ptr) -> Ptr;
    fn dbus_pending_call_unref(pending: Ptr);
    fn dbus_connection_flush(bus: Ptr);
    fn dbus_message_unref(message: Ptr);
    fn dbus_message_get_type(message: Ptr) -> i32;
    fn dbus_message_get_sender(message: Ptr) -> Str;
    fn cellular_sender_pid(unique: Str) -> u32;
    fn dbus_message_new_method_call(
        destination: Str,
        path: Str,
        interface: Str,
        method: Str,
    ) -> Ptr;
    fn dbus_message_set_auto_start(message: Ptr, enabled: i32);
    fn dbus_message_has_sender(message: Ptr, name: Str) -> i32;
    fn dbus_message_is_error(message: Ptr, name: Str) -> i32;
    fn dbus_message_iter_init(message: Ptr, iter: *mut Iter) -> i32;
    fn dbus_message_iter_get_arg_type(iter: *mut Iter) -> i32;
    fn dbus_message_iter_get_basic(iter: *mut Iter, out: *mut c_void);
    fn dbus_message_iter_recurse(iter: *mut Iter, child: *mut Iter);
    fn dbus_message_iter_next(iter: *mut Iter) -> i32;
    fn dbus_message_has_path(message: Ptr, path: Str) -> i32;
    fn dbus_message_has_destination(message: Ptr, name: Str) -> i32;
    fn dbus_message_is_method_call(message: Ptr, interface: Str, method: Str) -> i32;
    fn dbus_message_has_signature(message: Ptr, signature: Str) -> i32;
    fn dbus_message_get_args(message: Ptr, error: Ptr, first: i32, ...) -> i32;
    fn dbus_message_new_method_return(request: Ptr) -> Ptr;
    fn dbus_message_new_error(request: Ptr, name: Str, text: Str) -> Ptr;
    fn dbus_message_new_signal(path: Str, interface: Str, signal: Str) -> Ptr;
    fn dbus_message_append_args(message: Ptr, first: i32, ...) -> i32;
    fn dbus_message_iter_init_append(message: Ptr, iter: *mut Iter);
    fn dbus_message_iter_open_container(
        iter: *mut Iter,
        kind: i32,
        signature: Str,
        child: *mut Iter,
    ) -> i32;
    fn dbus_message_iter_close_container(iter: *mut Iter, child: *mut Iter) -> i32;
    fn dbus_message_iter_append_basic(iter: *mut Iter, kind: i32, data: *const c_void) -> i32;
    fn context_provider_init(bus: i32, name: Str) -> i32;
    fn context_provider_install_key(key: Str, clear: i32, callback: Ptr, target: Ptr);
    fn context_provider_set_integer(key: Str, value: i32);
    fn context_provider_set_string(key: Str, value: Str);
    fn context_provider_set_boolean(key: Str, value: i32);
    fn context_provider_set_null(key: Str);
    fn context_provider_stop();
}

pub struct Provider;
pub const KEYS: [Text; 8] = [
    c"Cellular.RegistrationStatus",
    c"Cellular.ServiceStatus",
    c"Cellular.NetworkName",
    c"Cellular.ExtendedNetworkName",
    c"Cellular.SignalBars",
    c"Cellular.PacketData",
    c"Cellular.DataTechnology",
    c"Cellular.Technology",
];

impl Provider {
    pub fn new() -> Result<Self> {
        unsafe {
            if context_provider_init(SYSTEM, CONTEXT.as_ptr()) == 0 {
                return Err(11);
            }
            for key in KEYS {
                context_provider_install_key(key.as_ptr(), 0, null_mut(), null_mut());
            }
        }
        Ok(Self)
    }

    pub fn publish(&self, state: State) {
        unsafe {
            context_provider_set_string(KEYS[0].as_ptr(), state.registration().1.as_ptr());
            context_provider_set_string(KEYS[1].as_ptr(), state.service().1.as_ptr());
            for key in &KEYS[2..4] {
                context_provider_set_string(key.as_ptr(), state.operator().as_ptr());
            }
            if cfg!(mobile) {
                context_provider_set_null(KEYS[4].as_ptr());
            } else {
                context_provider_set_integer(KEYS[4].as_ptr(), state.bars.into());
            }
            context_provider_set_boolean(KEYS[5].as_ptr(), 0);
            // The original catalog has no LTE label. Do not infer a legacy
            // technology from registration or report an active bearer.
            for key in &KEYS[6..] {
                context_provider_set_null(key.as_ptr());
            }
        }
    }
}

impl Drop for Provider {
    fn drop(&mut self) {
        unsafe { context_provider_stop() }
    }
}

#[repr(C)]
pub struct Field {
    name: Str,
    kind: i32,
    text: Str,
    number: i32,
}

impl Field {
    pub fn string(name: Text, value: Text) -> Self {
        Self {
            name: name.as_ptr(),
            kind: STRING,
            text: value.as_ptr(),
            number: 0,
        }
    }
    pub fn number(name: Text, kind: u8, number: i32) -> Self {
        Self {
            name: name.as_ptr(),
            kind: kind.into(),
            text: null(),
            number,
        }
    }
}

struct Message(Ptr);

impl Drop for Message {
    fn drop(&mut self) {
        unsafe { dbus_message_unref(self.0) }
    }
}

impl Message {
    fn owned(raw: Ptr) -> Result<Self> {
        if raw.is_null() {
            Err(12)
        } else {
            Ok(Self(raw))
        }
    }

    fn matches(&self, bus: &Bus, destination: Text, path: Text) -> bool {
        unsafe {
            dbus_message_has_path(self.0, path.as_ptr()) != 0
                && (dbus_message_has_destination(self.0, destination.as_ptr()) != 0
                    || dbus_message_has_destination(self.0, dbus_bus_get_unique_name(bus.0)) != 0)
        }
    }

    fn method(&self, interface: Text, member: Text, signature: Text) -> bool {
        unsafe {
            dbus_message_is_method_call(self.0, interface.as_ptr(), member.as_ptr()) != 0
                && dbus_message_has_signature(self.0, signature.as_ptr()) != 0
        }
    }

    fn error(&self, name: Text) -> Result<Self> {
        Self::owned(unsafe {
            dbus_message_new_error(self.0, name.as_ptr(), c"Unsupported request".as_ptr())
        })
    }

    fn reply(&self) -> Result<Self> {
        Self::owned(unsafe { dbus_message_new_method_return(self.0) })
    }

    fn strings(self, first: &CStr, second: Option<&CStr>) -> Result<Self> {
        let a = first.as_ptr();
        let ok = unsafe {
            if let Some(text) = second {
                let b = text.as_ptr();
                dbus_message_append_args(self.0, STRING, &a, STRING, &b, 0)
            } else {
                dbus_message_append_args(self.0, STRING, &a, 0)
            }
        };
        if ok == 0 { Err(13) } else { Ok(self) }
    }

    fn signal(path: Text, interface: Text, signal: Text) -> Result<Self> {
        Self::owned(unsafe {
            dbus_message_new_signal(path.as_ptr(), interface.as_ptr(), signal.as_ptr())
        })
    }

    fn properties(&self, state: State, net: bool, all: bool) -> Result<Self> {
        let (mut iface, mut prop): (Str, Str) = (null(), null());
        // The borrowed strings remain owned by this message for the call.
        let (interface, member) = unsafe {
            let ok = if all {
                dbus_message_get_args(self.0, null_mut(), STRING, &mut iface, 0)
            } else {
                dbus_message_get_args(self.0, null_mut(), STRING, &mut iface, STRING, &mut prop, 0)
            };
            if ok == 0 || iface.is_null() || (!all && prop.is_null()) {
                return Err(14);
            }
            (
                CStr::from_ptr(iface),
                if all {
                    None
                } else {
                    Some(CStr::from_ptr(prop))
                },
            )
        };
        let fields: &[Field] = if net && interface == NET {
            &[Field::string(c"Status", state.service().0)]
        } else if net && interface == REG {
            &[
                Field::string(c"RegistrationStatus", state.registration().0),
                Field::string(c"RegistrationRejectCode", c"Unknown"),
            ]
        } else if net && interface == SIGNAL {
            &[Field::number(c"SignalBars", b'i', state.bars.into())]
        } else if net && interface == OPERATOR {
            &[Field::string(c"OperatorName", state.operator())]
        } else if !net && interface == GPRS {
            &[
                Field::number(c"Attached", b'b', (cfg!(mobile) && state.registered()).into()),
                Field::number(c"Available", b'b', (cfg!(mobile) && state.registered()).into()),
            ]
        } else {
            return self.error(c"org.freedesktop.DBus.Error.UnknownInterface");
        };
        let selected = match member {
            Some(name) => match fields
                .iter()
                .find(|f| unsafe { CStr::from_ptr(f.name) } == name)
            {
                Some(field) => core::slice::from_ref(field),
                None => return self.error(c"org.freedesktop.DBus.Error.UnknownProperty"),
            },
            None => fields,
        };
        let reply = self.reply()?;
        let mut root = Iter::default();
        unsafe { dbus_message_iter_init_append(reply.0, &mut root) };
        if all {
            root.container(b'a', Some(c"{sv}"), |array| {
                for field in selected {
                    array.container(b'e', None, |entry| {
                        entry.append(STRING, (&field.name as *const Str).cast())?;
                        entry.variant(field)
                    })?;
                }
                Ok(())
            })?;
        } else {
            root.variant(&selected[0])?;
        }
        Ok(reply)
    }

    fn handle(&self, bus: &Bus, state: State) -> Result<Self> {
        if self.matches(bus, SIM, SIM_PATH) {
            if self.method(SIM, c"GetSIMStatus", c"") {
                return self.reply()?.strings(state.sim(), None);
            }
            if !cfg!(mobile) && self.method(c"com.nokia.csd.SIM.Identity", c"GetHPLMN", c"") {
                return if state.card == Card::Ready {
                    self.reply()?.strings(c"460", Some(c"00"))
                } else if state.card == Card::Absent {
                    self.error(c"com.nokia.csd.SIM.Error.NoSIM")
                } else {
                    self.error(c"com.nokia.csd.SIM.Error.SecurityCodeRequired")
                };
            }
        }
        let net = self.matches(bus, NET, NET_PATH);
        if net || self.matches(bus, GPRS, GPRS_PATH) {
            let all = self.method(PROPERTIES, c"GetAll", c"s");
            if all || self.method(PROPERTIES, c"Get", c"ss") {
                return self.properties(state, net, all);
            }
        }
        self.error(c"org.freedesktop.DBus.Error.UnknownMethod")
    }
}

pub struct Bus(Ptr);
pub const SERVICES: [Text; 4] = [SIM, NET, GPRS, CONTEXT];

fn bearer_names(retail: bool) -> &'static [Text] {
    if retail { &[GPRS] } else { &[SIM, NET, GPRS] }
}

impl Drop for Bus {
    fn drop(&mut self) {
        unsafe {
            dbus_connection_close(self.0);
            dbus_connection_unref(self.0)
        }
    }
}

impl Bus {
    pub fn client() -> Result<Self> {
        let ptr = unsafe { dbus_bus_get_private(SYSTEM, null_mut()) };
        if ptr.is_null() {
            return Err(16);
        }
        unsafe { dbus_connection_set_exit_on_disconnect(ptr, 0) };
        Ok(Self(ptr))
    }

    pub fn open() -> Result<Self> {
        let bus = Self::client()?;
        unsafe {
            for &name in bearer_names(cfg!(all(pr13_upstart, daily))) {
                // DBUS_NAME_FLAG_DO_NOT_QUEUE and PRIMARY_OWNER.
                if dbus_bus_request_name(bus.0, name.as_ptr(), 4, null_mut()) != 1 {
                    return Err(17);
                }
            }
        }
        Ok(bus)
    }

    fn send(&self, message: Message) -> Result<()> {
        if unsafe { dbus_connection_send(self.0, message.0, null_mut()) } == 0 {
            Err(18)
        } else {
            Ok(())
        }
    }

    pub fn reopen(self) -> Result<Self> {
        for &name in bearer_names(cfg!(all(pr13_upstart, daily))) {
            if unsafe { dbus_bus_release_name(self.0, name.as_ptr(), null_mut()) } != 1 {
                return Err(21);
            }
        }
        drop(self);
        Self::open()
    }

    pub fn poll(&self, state: State, first_gprs: &mut u32) -> Result<()> {
        if unsafe { dbus_connection_read_write(self.0, 5) } == 0 {
            return Err(19);
        }
        for _ in 0..32 {
            let raw = unsafe { dbus_connection_pop_message(self.0) };
            if raw.is_null() {
                break;
            }
            let message = Message(raw);
            if unsafe { dbus_message_get_type(raw) } == 1 {
                let reply = message.handle(self, state)?;
                // ICD2 starts before either observer. Attribute its first
                // successful GPRS GetAll via the bus, never a caller argument.
                if *first_gprs == 0
                    && message.matches(self, GPRS, GPRS_PATH)
                    && message.method(PROPERTIES, c"GetAll", c"s")
                    && unsafe { dbus_message_get_type(reply.0) } == 2
                {
                    *first_gprs = unsafe { cellular_sender_pid(dbus_message_get_sender(raw)) };
                }
                self.send(reply)?;
            }
        }
        Ok(())
    }

    pub fn changed(&self, old: State, new: State) -> Result<()> {
        if old.card != new.card {
            self.send(Message::signal(SIM_PATH, SIM, c"SIMStatus")?.strings(new.sim(), None)?)?;
        }
        if old.registration() != new.registration() {
            self.send(
                Message::signal(NET_PATH, REG, c"RegistrationChanged")?
                    .strings(new.registration().0, Some(c"Unknown"))?,
            )?;
        }
        if old.service() != new.service() {
            self.send(
                Message::signal(NET_PATH, NET, c"StatusChanged")?.strings(new.service().0, None)?,
            )?;
        }
        if old.operator() != new.operator() {
            self.send(
                Message::signal(NET_PATH, OPERATOR, c"OperatorNameChanged")?
                    .strings(new.operator(), None)?,
            )?;
        }
        if old.bars != new.bars {
            let bars = i32::from(new.bars);
            let message = Message::signal(NET_PATH, SIGNAL, c"SignalBarsChanged")?;
            if unsafe { dbus_message_append_args(message.0, b'i'.into(), &bars, 0) } == 0 {
                return Err(20);
            }
            self.send(message)?;
        }
        unsafe { dbus_connection_flush(self.0) };
        Ok(())
    }
}

// Opaque PR1.3 DBusMessageIter. The ARM32 binding checks the header's
// size and alignment at compile time. Iterators never outlive the message.
#[repr(C)]
#[derive(Default)]
struct Iter([u32; 14]);

impl Iter {
    fn container(
        &mut self,
        kind: u8,
        signature: Option<Text>,
        write: impl FnOnce(&mut Self) -> Result<()>,
    ) -> Result<()> {
        let mut inner = Self::default();
        let sig = signature.map_or(null(), CStr::as_ptr);
        if unsafe { dbus_message_iter_open_container(self, kind.into(), sig, &mut inner) } == 0 {
            return Err(15);
        }
        write(&mut inner)?;
        if unsafe { dbus_message_iter_close_container(self, &mut inner) } == 0 {
            return Err(15);
        }
        Ok(())
    }

    fn append(&mut self, kind: i32, data: *const c_void) -> Result<()> {
        if unsafe { dbus_message_iter_append_basic(self, kind, data) } == 0 {
            Err(15)
        } else {
            Ok(())
        }
    }

    fn variant(&mut self, field: &Field) -> Result<()> {
        let number = (&field.number as *const i32).cast();
        let (signature, data) = match field.kind {
            STRING => (c"s", (&field.text as *const Str).cast()),
            kind if kind == i32::from(b'i') => (c"i", number),
            kind if kind == i32::from(b'b') => (c"b", number),
            _ => return Err(15),
        };
        self.container(b'v', Some(signature), |inner| {
            inner.append(field.kind, data)
        })
    }

    fn child(&mut self) -> Self {
        let mut child = Self::default();
        unsafe { dbus_message_iter_recurse(self, &mut child) }
        child
    }
    fn next(&mut self) -> bool {
        unsafe { dbus_message_iter_next(self) != 0 }
    }
    fn matches(&mut self, field: &Field) -> bool {
        unsafe {
            if dbus_message_iter_get_arg_type(self) != field.kind {
                return false;
            }
            match field.kind {
                STRING => {
                    let mut ptr: Str = null();
                    dbus_message_iter_get_basic(self, (&mut ptr as *mut Str).cast());
                    !ptr.is_null() && CStr::from_ptr(ptr) == CStr::from_ptr(field.text)
                }
                kind if kind == i32::from(b'b') || kind == i32::from(b'i') => {
                    let mut value = 0i32;
                    dbus_message_iter_get_basic(self, (&mut value as *mut i32).cast());
                    value == field.number
                }
                _ => false,
            }
        }
    }
}

impl Message {
    fn fields(&self, signature: Text, expected: &[Field]) -> bool {
        let mut iter = Iter::default();
        if unsafe {
            dbus_message_get_type(self.0) != 2
                || dbus_message_has_signature(self.0, signature.as_ptr()) == 0
                || dbus_message_iter_init(self.0, &mut iter) == 0
        } {
            return false;
        }
        if signature == c"v" {
            return expected.len() == 1 && iter.child().matches(&expected[0]);
        }
        if signature == c"a{sv}" {
            let mut array = iter.child();
            let mut seen = 0u32;
            for _ in 0..expected.len() {
                if unsafe { dbus_message_iter_get_arg_type(&mut array) } != i32::from(b'e') {
                    return false;
                }
                let mut entry = array.child();
                let Some(index) = expected.iter().position(|f| {
                    entry.matches(&Field {
                        name: null(),
                        kind: STRING,
                        text: f.name,
                        number: 0,
                    })
                }) else {
                    return false;
                };
                if seen & (1 << index) != 0
                    || !entry.next()
                    || !entry.child().matches(&expected[index])
                {
                    return false;
                }
                seen |= 1 << index;
                array.next();
            }
            return unsafe { dbus_message_iter_get_arg_type(&mut array) == 0 };
        }
        expected
            .iter()
            .enumerate()
            .all(|(i, f)| (i == 0 || iter.next()) && iter.matches(f))
    }
}

impl Bus {
    // A pending call preserves the original sender even for DBus errors.
    // Qt 4 can turn an error into a local QDBusError with no sender.
    fn request(
        &self,
        owner: &CStr,
        target: (Text, Text),
        interface: Text,
        method: Text,
        args: Option<(Text, Option<Text>)>,
    ) -> Result<Message> {
        let (name, path) = target;
        let mut request = Message::owned(unsafe {
            dbus_message_new_method_call(
                name.as_ptr(),
                path.as_ptr(),
                interface.as_ptr(),
                method.as_ptr(),
            )
        })?;
        if let Some((a, b)) = args {
            request = request.strings(a, b)?
        }
        let mut pending = null_mut();
        unsafe {
            dbus_message_set_auto_start(request.0, 0);
            if dbus_connection_send_with_reply(self.0, request.0, &mut pending, 500) == 0
                || pending.is_null()
            {
                return Err(50);
            }
            dbus_pending_call_block(pending);
            let raw = dbus_pending_call_steal_reply(pending);
            dbus_pending_call_unref(pending);
            let reply = Message::owned(raw)?;
            if dbus_message_has_sender(reply.0, owner.as_ptr()) == 0 {
                return Err(51);
            }
            Ok(reply)
        }
    }

    pub fn check(&self, owner: &CStr, state: State) -> Result<()> {
        let sim = (SIM, SIM_PATH);
        let net = (NET, NET_PATH);
        let get = |interface, property| {
            self.request(
                owner,
                net,
                PROPERTIES,
                c"Get",
                Some((interface, Some(property))),
            )
        };
        let all = |target, interface| {
            self.request(
                owner,
                target,
                PROPERTIES,
                c"GetAll",
                Some((interface, None)),
            )
        };
        let status = self.request(owner, sim, SIM, c"GetSIMStatus", None)?;
        if !status.fields(c"s", &[Field::string(c"", state.sim())]) {
            return Err(35);
        }
        let hplmn = self.request(owner, sim, c"com.nokia.csd.SIM.Identity", c"GetHPLMN", None)?;
        let error = match state.card {
            Card::Absent => Some(c"com.nokia.csd.SIM.Error.NoSIM"),
            Card::Pin | Card::Puk => Some(c"com.nokia.csd.SIM.Error.SecurityCodeRequired"),
            Card::Ready => None,
        };
        if let Some(name) = error {
            if unsafe { dbus_message_is_error(hplmn.0, name.as_ptr()) } == 0 {
                return Err(36);
            }
        } else if !hplmn.fields(
            c"ss",
            &[Field::string(c"", c"460"), Field::string(c"", c"00")],
        ) {
            return Err(52);
        }
        if !all(net, REG)?.fields(
            c"a{sv}",
            &[
                Field::string(c"RegistrationStatus", state.registration().0),
                Field::string(c"RegistrationRejectCode", c"Unknown"),
            ],
        ) {
            return Err(37);
        }
        if !get(SIGNAL, c"SignalBars")?.fields(c"v", &[Field::number(c"", b'i', state.bars.into())])
        {
            return Err(38);
        }
        if !get(OPERATOR, c"OperatorName")?.fields(c"v", &[Field::string(c"", state.operator())]) {
            return Err(39);
        }
        if !get(NET, c"Status")?.fields(c"v", &[Field::string(c"", state.service().0)]) {
            return Err(53);
        }
        if !all((GPRS, GPRS_PATH), GPRS)?.fields(
            c"a{sv}",
            &[
                Field::number(c"Attached", b'b', (cfg!(mobile) && state.registered()).into()),
                Field::number(c"Available", b'b', (cfg!(mobile) && state.registered()).into()),
            ],
        ) {
            return Err(40);
        }
        let unknown = get(NET, c"UnknownProperty")?;
        if unsafe {
            dbus_message_is_error(
                unknown.0,
                c"org.freedesktop.DBus.Error.UnknownProperty".as_ptr(),
            )
        } == 0
        {
            return Err(41);
        }
        Ok(())
    }
}
