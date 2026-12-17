import socket, urllib.request, io, os, json, struct, threading, time
from datetime import datetime
from kivy.app import App
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import Image
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.core.image import Image as CoreImage
from kivy.clock import Clock
from kivy.core.window import Window

PORT_UDP = 5005

class AviZapisovac:
    def __init__(self, cesta, w=800, h=600, fps=20):
        self.f = open(cesta, "wb")
        self.w, self.h, self.fps, self.n, self.idx = w, h, fps, 0, []
        self.f.write(b'\x00' * 240)
        self.start = self.f.tell()

    def pridej(self, jpg):
        if len(jpg) % 2: jpg += b'\x00'
        off = self.f.tell() - self.start + 4
        self.f.write(b'00dc' + struct.pack('<I', len(jpg)) + jpg)
        self.idx.append((off, len(jpg)))
        self.n += 1

    def zavri(self):
        movi = self.f.tell() - self.start + 4
        self.f.write(b'idx1' + struct.pack('<I', len(self.idx) * 16))
        for off, sz in self.idx:
            self.f.write(b'00dc' + struct.pack('<III', 0x10, off, sz))
        end = self.f.tell()
        self.f.seek(0)
        us = int(1000000 / max(1, self.fps))
        avih = struct.pack('<IIIIIIIIIIIIII', us, 1000000, 0, 0x10, self.n, 0, 1, 200000, self.w, self.h, 0, 0, 0, 0)
        strh = struct.pack('<4s4sIHHIIIIIIIIhhhh', b'vids', b'MJPG', 0, 0, 0, 0, 1, self.fps, 0, self.n, 200000, 0, 0, 0, 0, self.w, self.h)
        strf = struct.pack('<IIIHH4sIIIII', 40, self.w, self.h, 1, 24, b'MJPG', self.w * self.h * 3, 0, 0, 0, 0)
        strl = b'LIST' + struct.pack('<I', 20 + len(strh) + len(strf)) + b'strlstrh' + struct.pack('<I', len(strh)) + strh + b'strf' + struct.pack('<I', len(strf)) + strf
        hdrl = b'LIST' + struct.pack('<I', 12 + len(avih) + len(strl)) + b'hdrlavih' + struct.pack('<I', len(avih)) + avih + strl
        hdr = b'RIFF' + struct.pack('<I', end - 8) + b'AVI ' + hdrl + b'LIST' + struct.pack('<I', movi) + b'movi'
        self.f.write(hdr.ljust(240, b'\x00'))
        self.f.close()

class DronKokpitLayout(FloatLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.cfg = os.path.join(App.get_running_app().user_data_dir, "ip_config.json")
        self.ip = self.nacti_ip()
        self.url = f"http://{self.ip}:8080/stream.mjpg"
        self.video = Image(allow_stretch=True, keep_ratio=True, size_hint=(1, 1))
        self.add_widget(self.video)

        panel = BoxLayout(orientation='vertical', size_hint=(None, None), size=(260, 125), pos_hint={'right': 0.99, 'top': 0.99}, spacing=5)
        r1 = BoxLayout(size_hint_y=None, height=38, spacing=5)
        self.ip_in = TextInput(text=self.ip, multiline=False, font_size='15sp', background_color=(0.15, 0.15, 0.15, 0.8), foreground_color=(1, 1, 1, 1))
        b_ip = Button(text="ULOŽIT IP", size_hint_x=0.45, font_size='13sp', background_color=(0.1, 0.5, 0.8, 0.9))
        b_ip.bind(on_press=self.uloz_ip)
        r1.add_widget(self.ip_in); r1.add_widget(b_ip)

        r2 = BoxLayout(size_hint_y=None, height=44, spacing=6)
        b_foto = Button(text="FOTO", font_size='15sp', bold=True, background_color=(0.2, 0.6, 0.3, 0.9))
        b_foto.bind(on_press=self.vyfot)
        self.b_rec = Button(text="REC VIDEO", font_size='15sp', bold=True, background_color=(0.25, 0.25, 0.25, 0.9))
        self.b_rec.bind(on_press=self.prepni_rec)
        r2.add_widget(b_foto); r2.add_widget(self.b_rec)

        self.lbl = Label(text="", size_hint_y=None, height=26, font_size='14sp', color=(0.3, 1, 0.4, 1))
        panel.add_widget(r1); panel.add_widget(r2); panel.add_widget(self.lbl)
        self.add_widget(panel)

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.jpg, self.akt_jpg, self.bezi, self.re_vid, self.rec = None, None, True, False, None
        self.lock = threading.Lock()
        self.jizda = self.zat = self.vert = 0.0
        self.kam = self.rst = self.prep = 0
        self.b_plus = self.b_minus = False

        threading.Thread(target=self.vlakno_videa, daemon=True).start()
        Clock.schedule_interval(self.prekresli, 1.0 / 35.0)
        Clock.schedule_interval(self.odesli, 0.04)
        Window.bind(on_keyboard=self.klavesa, on_joy_axis=self.osa, on_joy_button_down=self.btn_dolu, on_joy_button_up=self.btn_nahoru)

    def slozka(self):
        c = "/sdcard/Pictures/ROV_Kokpit"
        try: os.makedirs(c, exist_ok=True); return c
        except:
            fb = os.path.join(App.get_running_app().user_data_dir, "media")
            os.makedirs(fb, exist_ok=True); return fb

    def zprava(self, txt, col=(0.3, 1, 0.4, 1)):
        self.lbl.text, self.lbl.color = txt, col
        Clock.unschedule(self.smaz_lbl)
        if not self.rec: Clock.schedule_once(self.smaz_lbl, 3.0)

    def smaz_lbl(self, dt):
        if not self.rec: self.lbl.text = ""

    def vyfot(self, *a):
        if not self.akt_jpg: return self.zprava("Čekám na obraz...", (1, 0.4, 0.4, 1))
        try:
            nazev = f"ROV_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
            with open(os.path.join(self.slozka(), nazev), "wb") as f: f.write(self.akt_jpg)
            self.zprava(f"Uloženo: {nazev}")
        except: self.zprava("Chyba ukládání!", (1, 0.3, 0.3, 1))

    def prepni_rec(self, *a):
        with self.lock:
            if not self.rec:
                if not self.akt_jpg: return self.zprava("Čekám na obraz...", (1, 0.4, 0.4, 1))
                try:
                    self.vid_nazev = f"ROV_{datetime.now().strftime('%Y%m%d_%H%M%S')}.avi"
                    self.rec = AviZapisovac(os.path.join(self.slozka(), self.vid_nazev))
                    self.b_rec.text, self.b_rec.background_color = "STOP REC", (0.85, 0.15, 0.15, 0.95)
                    self.lbl.text, self.lbl.color = f"REC: {self.vid_nazev}", (1, 0.3, 0.3, 1)
                except: self.zprava("Chyba videa!", (1, 0.3, 0.3, 1))
            else:
                try: self.rec.zavri()
                except: pass
                self.rec = None
                self.b_rec.text, self.b_rec.background_color = "REC VIDEO", (0.25, 0.25, 0.25, 0.9)
                self.zprava(f"Video uloženo: {self.vid_nazev}")

    def nacti_ip(self):
        try:
            if os.path.exists(self.cfg): return json.load(open(self.cfg)).get("ip", "192.168.0.150")
        except: pass
        return "192.168.0.150"

    def uloz_ip(self, *a):
        ip = self.ip_in.text.strip()
        if ip:
            self.ip, self.url, self.re_vid, self.ip_in.focus = ip, f"http://{ip}:8080/stream.mjpg", True, False
            try: json.dump({"ip": ip}, open(self.cfg, "w"))
            except: pass

    def vlakno_videa(self):
        while self.bezi:
            try:
                self.re_vid = False
                st = urllib.request.urlopen(self.url, timeout=4)
                buf = b''
                while self.bezi and not self.re_vid:
                    kus = st.read(8192)
                    if not kus: break
                    buf += kus
                    k = buf.rfind(b'\xff\xd9')
                    if k != -1:
                        s = buf.rfind(b'\xff\xd8', 0, k)
                        if s != -1:
                            sn = buf[s:k+2]
                            self.jpg = self.akt_jpg = sn
                            with self.lock:
                                if self.rec:
                                    try: self.rec.pridej(sn)
                                    except: pass
                        buf = buf[k+2:]
                    if len(buf) > 200000: buf = b''
            except: time.sleep(0.5)

    def prekresli(self, dt):
        if self.jpg:
            d, self.jpg = io.BytesIO(self.jpg), None
            try: self.video.texture = CoreImage(d, ext="jpg").texture
            except: pass

    def klavesa(self, w, key, *a): return True if (key == 27 and not self.ip_in.focus) else False

    def osa(self, w, sid, aid, val):
        h = round(val / 32768.0, 2)
        if abs(h) < 0.14: h = 0.0
        if aid == 1: self.jizda = -h
        elif aid == 0: self.zat = h
        elif aid == 3: self.vert = -h
        elif aid == 4: self.b_minus = h > 0.2

    def btn_dolu(self, w, sid, bid):
        if bid == 0: self.kam = -1
        elif bid == 3: self.kam = 1
        elif bid == 1: self.rst = 1
        elif bid == 2: self.prep = 1
        elif bid in (4, 6, 9): self.b_plus = True
        elif bid in (7, 10): self.b_minus = True

    def btn_nahoru(self, w, sid, bid):
        if bid in (0, 3): self.kam = 0
        elif bid == 1: self.rst = 0
        elif bid == 2: self.prep = 0
        elif bid in (4, 6, 9): self.b_plus = False
        elif bid in (7, 10): self.b_minus = False

    def odesli(self, dt):
        led = 1 if self.b_plus else (-1 if self.b_minus else 0)
        msg = f"{self.jizda},{self.zat},{self.vert},{self.kam},{self.rst},{self.prep},{led}"
        try:
            self.sock.sendto(msg.encode(), (self.ip, PORT_UDP))
            if self.prep == 1: self.prep = 0
        except: pass

class DronApp(App):
    def build(self):
        Window.clear_color = (0.05, 0.05, 0.05, 1)
        return DronKokpitLayout()
    def on_stop(self):
        self.root.bezi = False
        with self.root.lock:
            if self.root.rec:
                try: self.root.rec.zavri()
                except: pass

if __name__ == '__main__':
    DronApp().run()
