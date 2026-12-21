"""Studio layout. No audio work takes place in the paint or animation paths."""
from PySide6.QtCore import Qt, QUrl, QSize
from PySide6.QtGui import QKeySequence, QShortcut, QDesktopServices
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QGridLayout, QButtonGroup,
                               QSlider, QWidget, QSizePolicy)
from visuals import (Backdrop, Card, Segments, Switch, Trace, Meter, panel, icon,
                     logo, label, button, row, AUTHOR, VERSION, RELEASE)


DISPLAY = {'Dame':'Feminine', 'Lys dame':'Bright', 'Dyp':'Deep', 'Ekko':'Echo', 'Ekorn':'Chipmunk'}


def display(name):
    return DISPLAY.get(name,name)


def caption(name,text):
    art=label('')
    art.setPixmap(icon(name,'#a74009').pixmap(21,21))
    return art,label(text,'head')


class Studio(Backdrop):
    def build(self):
        self.body=QVBoxLayout(self)
        self.body.setContentsMargins(26,12,26,10)
        self.body.setSpacing(6)
        self.build_header()
        self.build_profiles()
        center=QHBoxLayout()
        center.setSpacing(10)
        self.body.addLayout(center,3)
        self.build_devices(center)
        self.build_tuning(center)
        self.build_console()
        self.build_footer()
        self.set_mode('idle')

    def build_header(self):
        mark=label('')
        mark.setPixmap(logo(120).scaled(35,35,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        self.banks=QButtonGroup(self)
        for i,name in enumerate(('Effects','AI voices','E-girl / Anime','Soundboard')):
            b=button(name,'tab')
            b.setCheckable(True)
            b.setToolTip(('Local effects without a voice model','Local AI voice conversion',
                          'Anime and VTuber voices for personal use','Preview a pad privately or mix it with your live voice')[i])
            self.banks.addButton(b,i)
        self.banks.idClicked.connect(self.bank)
        self.tabs=Segments(self.banks.buttons())
        self.personal_btn=button('My voice','route')
        self.personal_btn.setToolTip('Read once to personalize all 25 presets, including Effects')
        self.personal_btn.clicked.connect(self.personal_dialog)
        self.samples=button('  Voice lab','','flask')
        self.samples.setToolTip('Record once to compare voices or delivery styles')
        self.samples.clicked.connect(self.sample_dialog)
        heading=QGridLayout()
        heading.setContentsMargins(5,0,6,0)
        heading.setColumnStretch(0,1)
        heading.setColumnStretch(2,1)
        heading.addLayout(row(mark,label('Voxora','title'),None,gap=9),0,0)
        heading.addWidget(self.tabs,0,1)
        heading.addLayout(row(None,self.personal_btn,self.samples,gap=6),0,2)
        self.body.addLayout(heading)
        self.heading=label('','voice')
        self.heading.setTextFormat(Qt.RichText)
        self.subtitle=label('','meta')
        self.base_note=label('','dim')
        intro=QVBoxLayout()
        intro.setSpacing(0)
        intro.addStretch(1)
        intro.addWidget(self.heading)
        intro.addLayout(row(self.subtitle,self.base_note,None,gap=7))
        intro.addStretch(1)
        self.trace=Trace()
        self.delivery=self.combo()
        self.delivery.setAccessibleName('AI delivery')
        self.delivery.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed)
        self.delivery.setFixedWidth(138)
        for name,info in (
            ('Natural','Follow your vocal range and soften hard consonants'),
            ('Expressive','Bring out pitch changes and emphasis'),
            ('Distinct','Reduce source coloration on supported models'),
            ('Classic','Keep the original v2.0 pitch and tone'),
            ('Revoice','Adjust vowel resonance for your register and keep the consonants clear')):
            self.delivery.addItem(name,name.lower())
            self.delivery.setItemData(self.delivery.count()-1,info,Qt.ToolTipRole)
        self.delivery.setCurrentIndex(max(0,self.delivery.findData(self.pick.get('delivery','natural'))))
        self.delivery.setToolTip('Delivery style for all local AI voices. Try each in Voice lab.')
        self.delivery.currentIndexChanged.connect(self.adjust)
        self.demo=button('  Preview','','listen')
        self.demo.setToolTip('Hear the selected voice with a Norwegian sample. Your mic stays off.')
        self.demo.clicked.connect(self.example)
        self.test=button('  Calibrate · 5s','','tune')
        self.test.setToolTip('Measure your pitch and hear a private preview. No recording is saved.')
        self.test.clicked.connect(self.calibrate)
        hero=QHBoxLayout()
        hero.setSpacing(12)
        hero.setContentsMargins(8,1,6,7)
        hero.addLayout(intro)
        hero.addSpacing(12)
        hero.addWidget(self.trace,1)
        hero.addSpacing(12)
        hero.addWidget(self.delivery)
        hero.addWidget(self.demo)
        hero.addWidget(self.test)
        self.body.addLayout(hero,1)

    def build_profiles(self):
        self.profiles=QButtonGroup(self)
        self.profile_area=QWidget()
        self.grid_cards=cards=QGridLayout(self.profile_area)
        cards.setContentsMargins(0,0,0,0)
        cards.setHorizontalSpacing(5)
        cards.setVerticalSpacing(2)
        self.cards=[]
        self.keys=[]
        for i in range(9):
            card=Card(i,'')
            self.cards.append(card)
            card.setToolTip(f'Press {i+1} while Voxora is active')
            self.profiles.addButton(card,i)
            cards.addWidget(card,i//4,i%4)
            key=QShortcut(QKeySequence(str(i+1)),self)
            key.activated.connect(lambda n=i:self.key_press(n))
            self.keys.append(key)
        self.profiles.idClicked.connect(self.select)
        self.body.addWidget(self.profile_area,2)

    def build_devices(self,center):
        audio,route=panel()
        center.addWidget(audio,11)
        self.route_layout=route
        self.whole=Switch('System-wide')
        self.whole.setToolTip('Use the virtual microphone as the Windows default until you stop')
        self.listen=Switch('Hear myself')
        self.listen.setToolTip('Monitor the changed voice in your headphones')
        for b,key in ((self.whole,'whole'),(self.listen,'hear')):
            devices = self.cables if key=='whole' else self.phones
            b.setChecked(bool(devices) and bool(self.pick.get(key,True)))
            b.toggled.connect(self.update_help)
        route.addLayout(row(*caption('mic','Audio'),None,self.whole,self.listen,gap=9))
        self.mic=self.combo()
        self.fill(self.mic,self.inputs,[self.pick.get('input'),'Microphone','Mikrofon'])
        self.output=self.combo()
        self.fill(self.output,self.cables,[self.pick.get('v2_cable'),'Sonar - Microphone','HitPaw','CABLE Input'])
        self.output.currentIndexChanged.connect(self.update_help)
        self.headphones=self.combo()
        self.fill(self.headphones,self.phones,[self.pick.get('phones'),'Headphones','Headset'])
        self.hp_control=QSlider(Qt.Horizontal)
        self.hp_control.setRange(-18,12)
        self.hp_control.setFixedHeight(22)
        self.hp_control.setCursor(Qt.PointingHandCursor)
        self.hp_control.setToolTip('Headphone volume only. Does not affect what others hear.')
        val=self.pick.get('monitor_db',4)
        self.hp_control.setValue(val if isinstance(val,int) else 4)
        self.hp_value=label('','value')
        self.hp_value.setFixedWidth(55)
        self.hp_value.setAlignment(Qt.AlignVCenter|Qt.AlignRight)
        self.hp_control.valueChanged.connect(self.adjust_monitor)
        self.adjust_monitor()
        route.addStretch(1)
        for title,component in [('Microphone',self.mic),('Virtual mic',self.output),
                                 ('Headphones',self.headphones),('Monitor',self.hp_control)]:
            lbl=label(title)
            lbl.setFixedWidth(87)
            lbl.setBuddy(component)
            component.setAccessibleName(title)
            if component is self.hp_control:
                route.addLayout(row(lbl,component,self.hp_value,gap=6))
            else:
                if component.count()==0:
                    component.setPlaceholderText('Device unavailable')
                component.setToolTip(component.currentText())
                component.currentTextChanged.connect(component.setToolTip)
                route.addLayout(row(lbl,component,gap=6))
            route.addStretch(1)
        self.help=label('','dim')
        self.help.setWordWrap(True)
        self.help.setMinimumHeight(34)
        route.addWidget(self.help)

    def build_tuning(self,center):
        tuning,box=panel()
        self.tune_layout=box
        center.addWidget(tuning,10)
        self.reset=button(' Reset','link','reset')
        self.reset.setIconSize(QSize(15,15))
        self.reset.clicked.connect(self.restore)
        self.reset.setToolTip('Reset adjustments for the selected voice')
        self.auto=Switch('Auto pitch')
        self.auto.setChecked(self.pick.get('auto',True))
        self.auto.clicked.connect(lambda: self.select(self.index))
        self.auto.setToolTip('Match the target frequency while keeping your natural intonation')
        box.addLayout(row(*caption('levels','Voice tuning'),None,self.auto,self.reset,gap=8))
        box.setSpacing(3)
        for title,lo,hi,hint in [
            ('Pitch',-24,32,'Shift pitch by a number of semitones'),
            ('Tone',-16,16,'Shift the formants for a fuller or lighter voice'),
            ('Volume',-18,14,'Adjust the signal sent to both outputs'),
            ('Effect strength',0,100,'Adjust the intensity of the effect')]:
            box.addStretch(1)
            readout=label('','value')
            cap=label(title)
            if title=='Effect strength':
                self.mix_label=cap
            box.addLayout(row(cap,None,readout))
            slide=QSlider(Qt.Horizontal)
            slide.setRange(lo,hi)
            slide.setFixedHeight(21)
            slide.setAccessibleName(title)
            slide.setToolTip(hint)
            slide.setCursor(Qt.PointingHandCursor)
            self.rows.append((slide,readout))
            box.addWidget(slide)
        for slider,_ in self.rows:
            slider.valueChanged.connect(self.adjust)

    def build_console(self):
        foot,bottom=panel()
        bottom.setContentsMargins(24,13,19,17)
        self.body.addWidget(foot)
        self.status=label('Ready','state')
        self.notes=label('Microphone off','dim')
        self.notes.setWordWrap(True)
        self.action=button('','primary')
        self.action.setMinimumSize(161,48)
        self.action.clicked.connect(self.toggle)
        info=QVBoxLayout()
        info.setSpacing(2)
        info.addWidget(self.status)
        info.addWidget(self.notes)
        meters=QVBoxLayout()
        meters.setSpacing(5)
        self.meters=(Meter(),Meter())
        for name,m in zip(('Input','Output'),self.meters):
            lbl=label(name,'dim')
            lbl.setFixedWidth(50)
            m.setAccessibleName(name+' level')
            meters.addLayout(row(lbl,m,gap=6))
        strip=QHBoxLayout()
        strip.setSpacing(26)
        strip.addLayout(info,12)
        strip.addLayout(meters,11)
        strip.addWidget(self.action)
        bottom.addLayout(strip)

    def build_footer(self):
        self.terms=button('Personal use · Credits','foot')
        self.terms.clicked.connect(self.show_terms)
        self.author=button(' @'+AUTHOR,'foot','github')
        self.author.setIconSize(QSize(16,16))
        self.author.setToolTip('Open github.com/'+AUTHOR)
        self.author.clicked.connect(lambda: QDesktopServices.openUrl(QUrl('https://github.com/'+AUTHOR)))
        self.motion_btn=button('','foot')
        self.motion_btn.setIconSize(QSize(16,16))
        self.motion_btn.clicked.connect(lambda: self.toggle_motion(not self.motion))
        self.toggle_motion(self.pick.get('motion',True))
        self.fast_send=Switch('Fast send')
        self.fast_send.setChecked(bool(self.pick.get('fast_send',True)))
        self.fast_send.setToolTip('Start with 30 ms less buffering on the virtual mic. Automatically increase it after an underrun. Turn off for unstable systems.')
        footer=row(label(f'Voxora  v{VERSION}  ·  {RELEASE}','dim'),self.author,None,self.terms,9,self.fast_send,9,self.motion_btn,gap=10)
        footer.setContentsMargins(9,0,8,0)
        self.body.addLayout(footer)

    def toggle_motion(self,enabled):
        self.set_motion(enabled)
        self.trace.push(None)
        self.motion_btn.setIcon(icon('pause' if enabled else 'resume'))
        self.motion_btn.setText(' Pause motion' if enabled else ' Enable motion')
        self.pick['motion']=enabled
