"""Strict checks that tie a retrieved excerpt to one question and one answer.

The generator copies an excerpt verbatim from a retrieved article. These checks
confirm that the excerpt names the marked answer, names no distractor, concerns
the subject of the question, and that an English alias for a Hindi answer is a
plausible rendering of that answer.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from app.modules.content.sources import parse_wiki_url

GROUNDING_MODE = "strict"
MIN_EXCERPT = 30
MAX_EXCERPT = 600

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_STOP = frozenset(
    """the a an of in on at to for from by with and or is was were are be been being who whom whose what which when
    where how why did do does has have had his her its their this that these those as into about after before during
    first known called named name famous one many much year years film movie actor actress player team played play
    plays role directed director starred starring star series show serial group member members dish food made made
    according following became become won win won given called also known""".split()
)

# Consonant classes shared by Devanagari and Latin spellings.
_DEV_CLASS = {
    **dict.fromkeys("कखगघक़ख़ग़ङ", "K"),
    **dict.fromkeys("चछजझज़ञशषस", "S"),
    **dict.fromkeys("टठडढतथदधड़ढ़", "T"),
    **dict.fromkeys("नण", "N"),
    **dict.fromkeys("पफबभवफ़", "P"),
    **dict.fromkeys("म", "M"),
    **dict.fromkeys("रऋृ", "R"),
    **dict.fromkeys("लळ", "L"),
    "ं": "N",
    "ँ": "N",
}

# Common answers whose Hindi form is a translation or exonym.
EXONYMS: dict[str, tuple[str, ...]] = {
    "india": ("भारत",), "egypt": ("मिस्र",), "china": ("चीन",), "greece": ("यूनान",), "sun": ("सूर्य", "सूरज"),
    "moon": ("चंद्रमा", "चाँद", "चांद"), "earth": ("पृथ्वी", "धरती"), "mars": ("मंगल",), "venus": ("शुक्र",),
    "jupiter": ("बृहस्पति",), "saturn": ("शनि",), "mercury": ("बुध", "पारा"), "uranus": ("अरुण",),
    "neptune": ("वरुण",), "pluto": ("यम",), "pacific ocean": ("प्रशांत महासागर",), "pacific": ("प्रशांत",),
    "atlantic ocean": ("अटलांटिक महासागर", "अंध महासागर"), "indian ocean": ("हिंद महासागर", "हिन्द महासागर"),
    "arctic ocean": ("आर्कटिक महासागर",), "bay of bengal": ("बंगाल की खाड़ी",), "arabian sea": ("अरब सागर",),
    "red sea": ("लाल सागर",), "black sea": ("काला सागर",), "dead sea": ("मृत सागर",),
    "mediterranean sea": ("भूमध्य सागर",), "ganges": ("गंगा",), "indus": ("सिंधु",), "tiger": ("बाघ",),
    "bengal tiger": ("बंगाल टाइगर", "रॉयल बंगाल टाइगर", "बाघ"), "lion": ("शेर", "सिंह"), "elephant": ("हाथी",),
    "peacock": ("मोर",), "peafowl": ("मोर",), "indian peafowl": ("मोर", "भारतीय मोर"), "swan": ("हंस",),
    "owl": ("उल्लू",), "mouse": ("चूहा", "मूषक"), "rat": ("चूहा",), "bull": ("बैल",), "horse": ("घोड़ा",),
    "snake": ("सांप", "साँप", "नाग"), "dog": ("कुत्ता",), "buffalo": ("भैंसा",), "crocodile": ("मगरमच्छ",),
    "lotus": ("कमल",), "mango": ("आम",), "rice": ("चावल",), "wheat": ("गेहूं", "गेहूँ"), "milk": ("दूध",),
    "curd": ("दही",), "yogurt": ("दही",), "yoghurt": ("दही",), "sugar": ("चीनी",), "jaggery": ("गुड़",),
    "salt": ("नमक",), "water": ("पानी", "जल"), "turmeric": ("हल्दी",), "saffron": ("केसर",), "cumin": ("जीरा",),
    "black pepper": ("काली मिर्च",), "pepper": ("काली मिर्च",), "cardamom": ("इलायची",), "cinnamon": ("दालचीनी",),
    "clove": ("लौंग",), "cloves": ("लौंग",), "mustard": ("सरसों", "राई"), "mustard oil": ("सरसों का तेल",),
    "coconut": ("नारियल",), "tamarind": ("इमली",), "potato": ("आलू",), "potatoes": ("आलू",), "onion": ("प्याज",),
    "garlic": ("लहसुन",), "ginger": ("अदरक",), "lentils": ("दाल",), "chickpeas": ("चना", "छोले"),
    "gram flour": ("बेसन",), "chickpea flour": ("बेसन",), "butter": ("मक्खन",), "honey": ("शहद",),
    "gold": ("सोना", "स्वर्ण"), "silver": ("चांदी", "चाँदी"), "iron": ("लोहा",), "copper": ("तांबा", "ताँबा"),
    "diamond": ("हीरा",), "marble": ("संगमरमर",), "white marble": ("सफेद संगमरमर", "सफ़ेद संगमरमर"),
    "sandstone": ("बलुआ पत्थर",), "red sandstone": ("लाल बलुआ पत्थर",), "fire": ("अग्नि", "आग"),
    "wind": ("वायु", "हवा"), "bow": ("धनुष",), "mace": ("गदा",), "trident": ("त्रिशूल",), "flute": ("बांसुरी", "बाँसुरी"),
    "conch": ("शंख",), "discus": ("चक्र",), "heart": ("हृदय", "दिल"), "liver": ("यकृत", "जिगर"),
    "kidney": ("गुर्दा", "वृक्क"), "lungs": ("फेफड़े",), "skin": ("त्वचा",), "brain": ("मस्तिष्क", "दिमाग"),
    "blood": ("रक्त", "खून"), "light": ("प्रकाश", "रोशनी"), "sound": ("ध्वनि", "आवाज़"), "gravity": ("गुरुत्वाकर्षण",),
    "west bengal": ("पश्चिम बंगाल",), "bengal": ("बंगाल",), "united states": ("संयुक्त राज्य अमेरिका", "अमेरिका"),
    "usa": ("अमेरिका",), "west germany": ("पश्चिम जर्मनी",), "south africa": ("दक्षिण अफ्रीका", "दक्षिण अफ़्रीका"),
    "south korea": ("दक्षिण कोरिया",), "north korea": ("उत्तर कोरिया",), "soviet union": ("सोवियत संघ",),
    "portuguese": ("पुर्तगाली",), "british": ("अंग्रेज़", "अंग्रेज", "ब्रिटिश"), "dutch": ("डच",),
    "french": ("फ्रांसीसी",), "spanish": ("स्पेनिश",), "russia": ("रूस",), "germany": ("जर्मनी",),
    "one": ("एक",), "two": ("दो",), "three": ("तीन",), "four": ("चार",), "five": ("पांच", "पाँच"), "six": ("छह", "छः"),
    "seven": ("सात",), "eight": ("आठ",), "nine": ("नौ",), "ten": ("दस",), "eleven": ("ग्यारह",), "twelve": ("बारह",),
    "fourteen": ("चौदह",), "eighteen": ("अठारह",), "twenty": ("बीस",), "hundred": ("सौ",),
    "red": ("लाल",), "blue": ("नीला",), "green": ("हरा",), "yellow": ("पीला",), "white": ("सफेद", "सफ़ेद"),
    "black": ("काला",), "north": ("उत्तर",), "south": ("दक्षिण",), "east": ("पूर्व",), "west": ("पश्चिम",),
    "tea": ("चाय",), "cheese": ("पनीर",), "spinach": ("पालक",), "sesame": ("तिल",), "peanut": ("मूंगफली",),
    "peanuts": ("मूंगफली",), "cashew": ("काजू",), "cashews": ("काजू",), "almonds": ("बादाम",), "millet": ("बाजरा",),
    "pearl millet": ("बाजरा",), "sorghum": ("ज्वार",), "fenugreek": ("मेथी",), "coriander": ("धनिया",),
    "mint": ("पुदीना",), "lemon": ("नींबू",), "banana": ("केला",), "fish": ("मछली",), "mutton": ("मटन",),
    "constitution of india": ("भारतीय संविधान", "भारत का संविधान"), "republic day": ("गणतंत्र दिवस",),
    "independence day": ("स्वतंत्रता दिवस",), "great wall of china": ("चीन की महान दीवार",),
    "milky way": ("आकाशगंगा",), "light year": ("प्रकाश वर्ष",), "photosynthesis": ("प्रकाश संश्लेषण",),
    "steam engine": ("भाप इंजन", "भाप का इंजन"), "printing press": ("छापाखाना", "प्रिंटिंग प्रेस"),
    "zero": ("शून्य",), "chess": ("शतरंज",), "goalkeeper": ("गोलकीपर",), "mother": ("माँ", "माता"),
    "father": ("पिता",), "brother": ("भाई",), "sister": ("बहन",), "wife": ("पत्नी",), "son": ("पुत्र", "बेटा"),
    "daughter": ("पुत्री", "बेटी"), "wealth": ("धन",), "knowledge": ("ज्ञान", "विद्या"), "music": ("संगीत",),
    "chariot": ("रथ",), "charioteer": ("सारथी",), "teacher": ("गुरु",), "monkey": ("वानर", "बंदर"),
    "bear": ("भालू",), "deer": ("हिरण",), "golden deer": ("स्वर्ण मृग", "सोने का हिरण"), "boar": ("वराह",),
    "tortoise": ("कछुआ", "कूर्म"), "axe": ("परशु", "फरसा"), "spear": ("भाला",), "sword": ("तलवार",),
    "wheel": ("पहिया", "चक्र"), "ring": ("अंगूठी",), "ocean": ("समुद्र", "महासागर"), "rain": ("वर्षा", "बारिश"),
    "death": ("मृत्यु",), "love": ("प्रेम",), "dance": ("नृत्य",), "war": ("युद्ध",),
}
for _line in """thumb=अंगूठा|right thumb=दाहिना अंगूठा,दायाँ अंगूठा|armour=कवच|armor=कवच|heaven=स्वर्ग|immortality=अमरता
immortality=अमरत्व|immortal=अमर|nectar=अमृत|curse=शाप|boon=वरदान|penance=तपस्या|austerities=तपस्या|sage=ऋषि|arrow=तीर,बाण
arrows=बाण,तीर|dice=पासा,चौपड़|game of dice=चौपड़|exile=वनवास|forest=वन,जंगल|bridge=सेतु,पुल|mountain=पर्वत,पहाड़
eagle=गरुड़,चील|vulture=गिद्ध|parrot=तोता|cow=गाय|camel=ऊँट|donkey=गधा|goat=बकरी|sheep=भेड़|pig=सूअर|fox=लोमड़ी
wolf=भेड़िया|rabbit=खरगोश|cat=बिल्ली|crow=कौआ|sparrow=गौरैया|pigeon=कबूतर|crane=सारस|duck=बत्तख|hen=मुर्गी|rooster=मुर्गा
frog=मेंढक|bat=चमगादड़|whale=व्हेल|shark=शार्क|dolphin=डॉल्फ़िन|octopus=ऑक्टोपस|butterfly=तितली|bee=मधुमक्खी|honeybee=मधुमक्खी
ant=चींटी|spider=मकड़ी|scorpion=बिच्छू|crocodile=मगरमच्छ|rhinoceros=गैंडा|rhino=गैंडा|one horned rhinoceros=एक सींग वाला गैंडा
leopard=तेंदुआ|cheetah=चीता|snow leopard=हिम तेंदुआ|red panda=लाल पांडा|white tiger=सफेद बाघ|white elephant=सफेद हाथी
ghee=घी|clarified butter=घी|buttermilk=छाछ|cream=मलाई|condensed milk=गाढ़ा दूध|black gram=उड़द,उड़द दाल|urad dal=उड़द दाल
pigeon peas=अरहर,तुअर|pigeon pea=अरहर,तुअर|chickpea=चना|green gram=मूंग|mung beans=मूंग|mung bean=मूंग|split peas=मटर
refined flour=मैदा|all purpose flour=मैदा|wheat flour=गेहूं का आटा,आटा|whole wheat flour=आटा|flour=आटा|rice flour=चावल का आटा
semolina=सूजी,रवा|sesame seeds=तिल|asafoetida=हींग|eggplant=बैंगन|aubergine=बैंगन|brinjal=बैंगन|pumpkin=कद्दू|peas=मटर
green peas=मटर|jackfruit=कटहल|pineapple=अनानास|grapes=अंगूर|dates=खजूर|raisins=किशमिश|walnuts=अखरोट|walnut=अखरोट
mustard seeds=राई,सरसों|chilli=मिर्च|chili=मिर्च|chillies=मिर्च|chilies=मिर्च|red chilli=लाल मिर्च|red chilies=लाल मिर्च
green chillies=हरी मिर्च|green chilies=हरी मिर्च|bay leaf=तेज पत्ता|bay leaves=तेज पत्ता|fennel=सौंफ|fennel seeds=सौंफ
carom seeds=अजवाइन|ajwain=अजवाइन|cauliflower=फूलगोभी|cabbage=पत्तागोभी|carrot=गाजर|carrots=गाजर|radish=मूली|okra=भिंडी
tomato=टमाटर|tomatoes=टमाटर|cucumber=खीरा|bitter gourd=करेला|bottle gourd=लौकी|drumstick=सहजन|yam=जिमीकंद|tapioca=साबूदाना
sago=साबूदाना|barley=जौ|maize=मक्का|corn=मक्का|finger millet=रागी|buckwheat=कुट्टू|oil=तेल|vegetable oil=वनस्पति तेल
coconut oil=नारियल तेल|coconut milk=नारियल का दूध|vinegar=सिरका|sugarcane=गन्ना|sugar syrup=चाशनी|rose water=गुलाब जल
apple=सेब|orange=संतरा|pomegranate=अनार|guava=अमरूद|papaya=पपीता|watermelon=तरबूज|melon=खरबूजा|plum=आलूबुखारा
fig=अंजीर|figs=अंजीर|pistachio=पिस्ता|pistachios=पिस्ता|almond=बादाम|dry fruits=मेवे|egg=अंडा|eggs=अंडे|chicken=चिकन,मुर्गा
meat=मांस|prawns=झींगा|shrimp=झींगा|crab=केकड़ा|bread=रोटी|flatbread=रोटी|rice water=मांड|banana leaf=केले का पत्ता
banana leaves=केले के पत्ते|bamboo=बांस|clay=मिट्टी|wood=लकड़ी|stone=पत्थर|bronze=कांसा|brass=पीतल|tin=टिन|lead=सीसा
zinc=जस्ता|coal=कोयला|pearl=मोती|pearls=मोती|ruby=माणिक|emerald=पन्ना|sapphire=नीलम|cotton=कपास,रुई|silk=रेशम|wool=ऊन
jute=जूट|leather=चमड़ा|glass=कांच|paper=कागज|sand=रेत|ice=बर्फ|snow=बर्फ|steam=भाप|air=हवा,वायु|smoke=धुआं|ash=राख
ashes=राख|soil=मिट्टी|rose=गुलाब|jasmine=चमेली|marigold=गेंदा|sunflower=सूरजमुखी|banyan=बरगद|banyan tree=बरगद
neem=नीम|peepal=पीपल|sandalwood=चंदन|tulsi=तुलसी|holy basil=तुलसी|grass=घास|leaves=पत्ते|roots=जड़ें|seeds=बीज
bones=हड्डियाँ|bone=हड्डी|teeth=दांत|eyes=आंखें|eye=आंख|ears=कान|nose=नाक|tongue=जीभ|stomach=पेट,आमाशय|intestine=आंत
small intestine=छोटी आंत|large intestine=बड़ी आंत|kidneys=गुर्दे|femur=फीमर,जांघ की हड्डी|muscles=मांसपेशियाँ|nerves=नसें
electricity=बिजली|magnetism=चुंबकत्व|friction=घर्षण|pressure=दाब|energy=ऊर्जा|heat=ऊष्मा|temperature=तापमान|force=बल
speed=गति|mass=द्रव्यमान|weight=भार|time=समय|acid=अम्ल|acids=अम्ल|salt water=खारा पानी|fresh water=मीठा पानी
earthquake=भूकंप|volcano=ज्वालामुखी|flood=बाढ़|drought=सूखा|lightning=बिजली|thunder=गरज|rainbow=इंद्रधनुष|clouds=बादल
desert=रेगिस्तान|island=द्वीप|river=नदी|lake=झील|sea=समुद्र|waterfall=झरना|valley=घाटी|cave=गुफा|glacier=हिमनद
equator=भूमध्य रेखा|tropic of cancer=कर्क रेखा|north pole=उत्तरी ध्रुव|south pole=दक्षिणी ध्रुव|solar system=सौरमंडल
galaxy=आकाशगंगा|comet=धूमकेतु|eclipse=ग्रहण|solar eclipse=सूर्य ग्रहण|lunar eclipse=चंद्र ग्रहण|full moon=पूर्णिमा
new moon=अमावस्या|summer=गर्मी|winter=सर्दी|spring=वसंत|autumn=शरद|monsoon=मानसून|telescope=दूरबीन|microscope=सूक्ष्मदर्शी
compass=कुतुबनुमा|clock=घड़ी|wheel=पहिया|ship=जहाज|boat=नाव|train=रेलगाड़ी|aeroplane=हवाई जहाज|airplane=हवाई जहाज
mirror=दर्पण,शीशा|lamp=दीपक|bell=घंटी|drum=ढोल|conch shell=शंख|lotus flower=कमल|jewel=रत्न|crown=मुकुट|throne=सिंहासन
palace=महल|temple=मंदिर|fort=किला|army=सेना|king=राजा|queen=रानी|prince=राजकुमार|princess=राजकुमारी|minister=मंत्री
grandfather=दादा|grandmother=दादी|uncle=चाचा,मामा|maternal uncle=मामा|grandson=पोता|granddaughter=पोती|twins=जुड़वां
friend=मित्र,दोस्त|student=शिष्य|disciple=शिष्य|devotee=भक्त|husband=पति|consort=पत्नी|eldest=ज्येष्ठ|youngest=सबसे छोटा
truth=सत्य,सच|courage=साहस|patience=धैर्य|devotion=भक्ति|duty=कर्तव्य|anger=क्रोध|greed=लोभ|pride=अहंकार|envy=ईर्ष्या
peace=शांति|victory=विजय|strength=शक्ति|power=शक्ति|beauty=सौंदर्य|wisdom=बुद्धि,ज्ञान|prosperity=समृद्धि|time=काल
destruction=विनाश|creation=सृष्टि|preservation=पालन|protection=रक्षा|justice=न्याय|celibacy=ब्रह्मचर्य|archery=धनुर्विद्या
wrestling=कुश्ती|mace fighting=गदा युद्ध|discus=सुदर्शन चक्र|thunderbolt=वज्र|plough=हल|noose=पाश|shield=ढाल
earrings=कुंडल|head=सिर|head=शीश|feet=पैर|foot=पैर|hand=हाथ|hands=हाथ|hair=बाल|thigh=जांघ|chest=छाती|navel=नाभि
national film award=राष्ट्रीय फिल्म पुरस्कार|national film awards=राष्ट्रीय फिल्म पुरस्कार|best actor=सर्वश्रेष्ठ अभिनेता
best actress=सर्वश्रेष्ठ अभिनेत्री|best director=सर्वश्रेष्ठ निर्देशक|best film=सर्वश्रेष्ठ फिल्म|best supporting actor=सर्वश्रेष्ठ सहायक अभिनेता
best supporting actress=सर्वश्रेष्ठ सहायक अभिनेत्री|best music director=सर्वश्रेष्ठ संगीत निर्देशक|best singer=सर्वश्रेष्ठ गायक
academy award=ऑस्कर,अकादमी पुरस्कार|nobel prize=नोबेल पुरस्कार|nobel peace prize=नोबेल शांति पुरस्कार|world cup=विश्व कप
asia cup=एशिया कप|asian games=एशियाई खेल|commonwealth games=राष्ट्रमंडल खेल|olympics=ओलंपिक|gold medal=स्वर्ण पदक
silver medal=रजत पदक|bronze medal=कांस्य पदक|captain=कप्तान|wicket keeper=विकेटकीपर|wicketkeeper=विकेटकीपर
batsman=बल्लेबाज|batter=बल्लेबाज|bowler=गेंदबाज|fast bowler=तेज गेंदबाज|spinner=स्पिनर|all rounder=ऑलराउंडर
century=शतक|double century=दोहरा शतक|hat trick=हैट्रिक|defender=डिफेंडर|forward=फॉरवर्ड|striker=स्ट्राइकर
leader=लीडर|main vocalist=मुख्य गायक|main dancer=मुख्य डांसर|vocalist=गायक|dancer=नर्तक|rapper=रैपर|director=निर्देशक
producer=निर्माता|singer=गायक|composer=संगीतकार|writer=लेखक|poet=कवि|scientist=वैज्ञानिक|mathematician=गणितज्ञ
astronomer=खगोलशास्त्री|painter=चित्रकार|emperor=सम्राट|persia=फारस|persian=फारसी|arabia=अरब|arabic=अरबी|rome=रोम
burma=बर्मा|ceylon=सीलोन|tibet=तिब्बत|europe=यूरोप|asia=एशिया|africa=अफ्रीका|north america=उत्तरी अमेरिका
south america=दक्षिण अमेरिका|central india=मध्य भारत|north india=उत्तर भारत|south india=दक्षिण भारत|east india=पूर्वी भारत
west india=पश्चिमी भारत|northeast india=पूर्वोत्तर भारत|southern india=दक्षिण भारत|northern india=उत्तर भारत
eastern india=पूर्वी भारत|western india=पश्चिमी भारत|new delhi=नई दिल्ली|old delhi=पुरानी दिल्ली|united kingdom=ब्रिटेन
england=इंग्लैंड|britain=ब्रिटेन|great britain=ग्रेट ब्रिटेन|switzerland=स्विट्जरलैंड|turkey=तुर्की|austria=ऑस्ट्रिया
sweden=स्वीडन|norway=नॉर्वे|poland=पोलैंड|ireland=आयरलैंड|scotland=स्कॉटलैंड|netherlands=नीदरलैंड|belgium=बेल्जियम
west indies=वेस्टइंडीज|new zealand=न्यूजीलैंड|sri lanka=श्रीलंका|japan=जापान|iran=ईरान|iraq=इराक|israel=इजराइल
thirteen=तेरह|fifteen=पंद्रह|sixteen=सोलह|seventeen=सत्रह|nineteen=उन्नीस|thirty=तीस|forty=चालीस|fifty=पचास
thousand=हजार|one hundred=सौ|purple=बैंगनी|pink=गुलाबी|grey=धूसर|brown=भूरा
monday=सोमवार|tuesday=मंगलवार|wednesday=बुधवार|thursday=गुरुवार|friday=शुक्रवार|saturday=शनिवार|sunday=रविवार
steaming=भाप में पकाना|steamed=भाप में पकाया|deep frying=तलना|frying=तलना|roasting=भूनना|fermentation=किण्वन
fermented=किण्वित|boiling=उबालना|sweet=मीठा|sour=खट्टा|bitter=कड़वा|spicy=तीखा|salty=नमकीन""".replace("\n", "|").split("|"):
    _en, _hi = _line.split("=")
    EXONYMS[_en] = (*EXONYMS.get(_en, ()), *_hi.split(","))


def fold(text: str) -> str:
    """Casefold, strip Latin accents and nukta, and normalize digits and punctuation."""
    value = unicodedata.normalize("NFKD", str(text or "")).translate(_DEV_DIGITS)
    out = []
    for ch in value:
        if ch == "\u093c" or ("\u0300" <= ch <= "\u036f"):
            continue
        out.append(ch)
    value = unicodedata.normalize("NFC", "".join(out)).casefold()
    value = value.replace("ँ", "ं").replace("&", " and ")
    value = re.sub(r"(?<=\d),(?=\d{3})", "", value)
    value = re.sub(r"[’'`]", "", value)
    value = re.sub(r"[^a-z0-9\u0900-\u0963\u0970-\u097f]+", " ", value)
    return " ".join(value.split())


def contains_phrase(haystack: str, needle: str) -> bool:
    """Whole-word containment, so '4' does not match '1947' and 'Ram' does not match 'Ramesh'."""
    wanted = fold(needle)
    return bool(wanted) and f" {wanted} " in f" {fold(haystack)} "


def _dev_skeleton(text: str) -> str:
    value = unicodedata.normalize("NFD", text)
    return _squeeze("".join(_DEV_CLASS.get(ch, "") for ch in value))


def _latin_skeleton(text: str) -> str:
    value = fold(text)
    for src, dst in (("sch", "s"), ("tch", "s"), ("ch", "s"), ("sh", "s"), ("ph", "f"), ("th", "t"), ("kh", "k"),
                     ("gh", "g"), ("ck", "k"), ("qu", "k"), ("x", "ks"), ("dg", "j"), ("tion", "sn"), ("kn", "n")):
        value = value.replace(src, dst)
    value = re.sub(r"c(?=[eiy])", "s", value)
    value = re.sub(r"g(?=[eiy])", "j", value)
    table = {**dict.fromkeys("kgcq", "K"), **dict.fromkeys("jsz", "S"), **dict.fromkeys("td", "T"), "n": "N",
             **dict.fromkeys("pbfvw", "P"), "m": "M", "r": "R", "l": "L"}
    return _squeeze("".join(table.get(ch, "") for ch in value))


def _squeeze(text: str) -> str:
    return re.sub(r"(.)\1+", r"\1", text)


_NUMBER_WORDS = {word: str(i) for i, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}


def alias_plausible(label: str, alias: str) -> bool:
    """Whether an English alias can stand for a Hindi answer label."""
    label, alias = (label or "").strip(), (alias or "").strip()
    if not label or not alias or not _DEVANAGARI.search(label) or _DEVANAGARI.search(alias):
        return False
    folded_alias, folded_label = fold(alias), fold(label)
    if len(folded_alias) < 2 and not folded_alias.isdigit():
        return False
    label_digits = re.findall(r"\d+", folded_label)
    alias_digits = re.findall(r"\d+", folded_alias) or ([_NUMBER_WORDS[folded_alias]] if folded_alias in _NUMBER_WORDS else [])
    if label_digits or (alias_digits and re.fullmatch(r"[\d\s]+", folded_alias)):
        if label_digits == alias_digits:
            return True
        if label_digits and alias_digits:
            return False
    for known in EXONYMS.get(folded_alias, ()):
        if fold(known) == folded_label or contains_phrase(label, known):
            return True
    left, right = _dev_skeleton(label), _latin_skeleton(alias)
    if not left or not right:
        return not left and not right
    if left == right:
        return True
    ratio = SequenceMatcher(None, left, right).ratio()
    if ratio >= 0.6:
        return True
    # Multi-word answers often mix a transliteration with a translated word.
    label_words = [_dev_skeleton(word) for word in label.split()]
    alias_words = [_latin_skeleton(word) for word in folded_alias.split()]
    matched = sum(
        1 for word in alias_words
        if len(word) >= 2 and any(other and SequenceMatcher(None, word, other).ratio() >= 0.75 for other in label_words)
    )
    return matched >= 1 and matched * 2 >= len([word for word in alias_words if len(word) >= 2])


def alias_confirmed(label: str, alias: str, lookup=None) -> bool:
    """Plausible transliteration, or the title Wikipedia's Hindi edition gives the same subject."""
    if alias_plausible(label, alias):
        return True
    if not _DEVANAGARI.search(label or "") or not (alias or "").strip() or _DEVANAGARI.search(alias):
        return False
    if lookup is None:
        from app.modules.content.sources import wiki_hindi_title as lookup
    known = lookup(alias)
    return bool(known) and fold(known) == fold(label)


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def context_terms(text: str) -> set[str]:
    return {_stem(word) for word in fold(text).split() if (len(word) > 2 or word.isdigit()) and word not in _STOP}


_NEGATION = re.compile(r"(?i)\b(not|never|neither|nor|isnt|wasnt|didnt|werent|arent|no longer|instead of|rather than|unlike)\b")
_HEDGE = re.compile(
    r"(?i)\b(rumou?r|rumou?red|allegedly|disputed|debated|unclear|uncertain|apocryphal|falsely|myth that|some sources|"
    r"is believed by some|contested|some certainty|speculat\w+|supposedly|purportedly|is thought to|are thought to|"
    r"thought to have|is said to have|are said to have|may have|might have|could have|possibly|probably|perhaps|"
    r"historians? (?:believe|argue|suggest)|scholars? (?:believe|argue|suggest|differ)|claims? that|claimed that|"
    r"asserts? that|argues? that|suggests? that|theori[sz]\w*|one theory|another theory|one version|some versions|"
    r"other versions|another version|in some (?:versions|accounts|traditions|tellings)|some (?:accounts|traditions|believe|claim|say)|"
    r"others (?:believe|claim|say)|legend has it|anecdot\w*|"
    r"is often (?:credited|attributed|said)|often credited|widely believed|popularly believed|is believed|are believed|"
    r"believed to|presumed|presumably|apparently|reportedly|unconfirmed|unverified|erroneously|mistakenly|incorrectly)\b"
)


def _loose(word: str) -> str:
    """Spelling-insensitive form: 'ganesha' and 'ganesh', 'lakshmana' and 'laxman'."""
    if not word.isascii() or word.isdigit():
        return word
    word = word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith("ss") else word
    value = word.replace("x", "ks").replace("w", "v").replace("ph", "f").replace("ee", "i").replace("oo", "u")
    value = value.replace("sh", "s").replace("th", "t").replace("dh", "d").replace("bh", "b").replace("kh", "k")
    value = re.sub(r"(.)\1+", r"\1", value)
    return value[:-1] if len(value) > 4 and value.endswith("a") else value


def _same_word(a: str, b: str) -> bool:
    if a == b:
        return True
    if a.isdigit() or b.isdigit() or min(len(a), len(b)) < 4:
        return False
    if min(len(a), len(b)) < 5:
        return False
    return SequenceMatcher(None, a, b).ratio() >= 0.84


_GENERIC = frozenset("best award awards cup world film national international team club league championship final "
                     "pradesh nadu city state new north south east west pradesh india indian river sea ocean".split())


def mentions_loosely(haystack: str, needle: str) -> bool:
    """Whether the haystack names `needle`, allowing spelling variants and partial forms."""
    if contains_phrase(haystack, needle):
        return True
    wanted = [_loose(w) for w in fold(needle).split() if w not in {"the", "a", "an", "of", "and", "in"}]
    if not wanted:
        return False
    words = [_loose(w) for w in fold(haystack).split()]
    if len(wanted) == 1:
        return any(_same_word(wanted[0], w) for w in words)
    span = len(wanted) + 1
    for start in range(len(words)):
        if not any(_same_word(wanted[0], w) for w in words[start:start + 1]) and not _same_word(wanted[-1], words[start]):
            continue
        window = words[start:start + span]
        if all(any(_same_word(t, w) for w in window) for t in wanted):
            return True
    return False


def distractor_in_evidence(excerpt: str, distractor: str, *, answer: str = "", question: str = "") -> bool:
    """A distractor the evidence also names may be a second correct answer."""
    if contains_phrase(question, distractor):
        return False
    if mentions_loosely(excerpt, distractor):
        return True
    # 'ICC Hall of Fame' versus 'International Cricket Council Hall of Fame', '2021 World Cup' versus '2021 ODI World Cup'.
    skip = {_loose(w) for w in fold(f"{answer} {question}").split()} | {_loose(w) for w in _STOP | _GENERIC}
    distinct = [_loose(w) for w in fold(distractor).split() if (len(w) >= 4 or w.isdigit()) and _loose(w) not in skip]
    words = {_loose(w) for w in fold(excerpt).split()}
    named = [t for t in distinct if not t.isdigit()]
    return bool(named) and len(fold(distractor).split()) > 1 and all(any(_same_word(t, w) for w in words) for t in named)


_FREE_NAMES = frozenset(
    """india indian indias hindu hinduism mythology epic god goddess lord king queen ramayana mahabharata puranas purana
    bollywood kpop k pop korean korea south tv television ipl odi odis t20 t20i icc fifa uefa world cup test tests
    premier league i ii iii mr mrs dr sir shri sri ji film sage rishi maharishi maharaj maharaja demon prince princess""".split()
)
_NAME_EQUIV = {
    "oscar": "academy", "oscars": "academy", "ipl": "indian premier", "odi": "one day", "t20": "twenty20",
    "bengaluru": "bangalore", "bangalore": "bengaluru", "mumbai": "bombay", "bombay": "mumbai", "kolkata": "calcutta",
    "chennai": "madras", "usa": "united states", "america": "united states", "uk": "united kingdom",
    "britain": "united kingdom", "barca": "barcelona", "csk": "chennai", "rcb": "royal challengers", "kkr": "kolkata",
    "kbc": "kaun banega", "ddlj": "dilwale", "srk": "shah rukh", "bharat": "india", "diwali": "deepavali",
    "dipavali": "diwali", "swayamvara": "svayamvara", "swayamvar": "svayamvara", "ramayan": "ramayana",
    "mahabharat": "mahabharata", "ganga": "ganges", "ganges": "ganga", "laxman": "lakshmana", "yudhishthir": "yudhishthira",
    "dronacharya": "drona", "kansa": "kamsa", "kans": "kamsa", "meghnad": "indrajit", "meghnath": "indrajit",
    "bheem": "bhima", "bhim": "bhima", "shiv": "shiva", "ganesh": "ganesha", "vibhishan": "vibhishana",
    "bibhishan": "vibhishana", "kumbhkaran": "kumbhakarna", "sugreev": "sugriva", "vishwamitra": "vishvamitra",
    "parshuram": "parashurama", "eklavya": "ekalavya", "ashwathama": "ashwatthama", "ashwatthama": "asvatthama",
    "yashoda": "yasoda", "balram": "balarama", "sanjay": "sanjaya", "karthikeya": "kartikeya", "murugan": "kartikeya",
    "kuber": "kubera", "yamraj": "yama", "sheshnag": "shesha", "vasudev": "vasudeva", "kamdhenu": "kamadhenu",
    "chakravyuh": "chakravyuha", "chakravyuha": "chakravyuh", "pandav": "pandava", "pandavas": "pandava",
    "kaurav": "kaurava", "kauravas": "kaurava", "england": "english", "france": "french",
    "spain": "spanish", "germany": "german", "italy": "italian", "brazil": "brazilian", "argentina": "argentine",
    "australia": "australian", "japan": "japanese", "china": "chinese", "portugal": "portuguese", "greece": "greek",
    "egypt": "egyptian", "persia": "persian", "iran": "persian", "bengal": "bengali", "punjab": "punjabi",
    "gujarat": "gujarati", "maharashtra": "maharashtrian", "rajasthan": "rajasthani", "kerala": "malayali",
    "odisha": "odia", "assam": "assamese", "bihar": "bihari", "goa": "goan", "kashmir": "kashmiri", "awadh": "awadhi",
    "mughal": "mughlai", "hyderabad": "hyderabadi", "lucknow": "awadhi", "europe": "european", "asia": "asian",
    "africa": "african", "netherlands": "dutch", "holland": "netherlands", "rome": "roman", "earth": "earths",
    "moon": "lunar", "sun": "solar", "mars": "martian", "olympics": "olympic", "olympic": "olympics",
}


def unsupported_names(question: str, excerpt: str, title: str = "", answer: str = "") -> list[str]:
    """Proper names the question relies on that neither the excerpt nor the article title mentions."""
    if re.search(r"[\u0900-\u0963]", question or ""):
        return []
    known = f"{excerpt} {title} {answer}"
    words = {_loose(w) for w in fold(known).split()}
    compact = fold(known).replace(" ", "")
    tokens = re.findall(r"[^\W\d_][\w'’.\-]*|[.?!]", question or "")
    missing: list[str] = []
    for index, token in enumerate(tokens):
        if index == 0 or tokens[index - 1] in {".", "?", "!"} or not token[:1].isupper():
            continue
        parts = [p for p in fold(re.sub(r"['’]s$", "", token)).split() if len(p) > 2 and p not in _FREE_NAMES and p not in _STOP]
        if not parts:
            continue
        if all(any(_same_word(_loose(p), w) or (len(p) >= 5 and w[:5] == _loose(p)[:5]) for w in words) for p in parts):
            continue
        if any(p in compact for p in ["".join(parts)] if len(p) >= 4):
            continue
        if any(p in _NAME_EQUIV and contains_phrase(known, _NAME_EQUIV[p]) for p in parts):
            continue
        missing.append(token)
    return missing


def strict_evidence_issue(
    *,
    question: str,
    answer: str,
    excerpt: str,
    source: str,
    distractors: list[str] | None = None,
) -> str | None:
    """Return why an excerpt cannot support this question, or None when it can.

    `question`, `answer` and `distractors` are in the language of the excerpt.
    """
    excerpt = " ".join((excerpt or "").split())
    if len(excerpt) < MIN_EXCERPT:
        return "evidence-too-short"
    if len(excerpt) > MAX_EXCERPT:
        return "evidence-too-long"
    folded_excerpt, folded_answer = fold(excerpt), fold(answer)
    if not folded_answer or not contains_phrase(excerpt, answer):
        return "evidence-does-not-support-answer"
    if contains_phrase(question, answer):
        return "answer-in-question"
    if _HEDGE.search(excerpt):
        return "evidence-hedged"
    position = f" {folded_excerpt} ".find(f" {folded_answer} ")
    before = f" {folded_excerpt} "[max(0, position - 45): position]
    if _NEGATION.search(before):
        return "evidence-negates-answer"
    for other in distractors or []:
        folded_other = fold(other)
        if not folded_other:
            continue
        if folded_other == folded_answer:
            return "duplicate-options"
        if distractor_in_evidence(excerpt, other, answer=answer, question=question):
            return "distractor-in-evidence"
    parsed = parse_wiki_url(source)
    title = re.sub(r"\s*\(.*?\)\s*", " ", parsed[1]) if parsed else ""
    asked = context_terms(question) - context_terms(answer)
    if not asked:
        asked = {_stem(word) for word in fold(question).split() if len(word) > 2} - context_terms(answer)
    available = context_terms(excerpt) | context_terms(title) | {_stem(w) for w in fold(excerpt + " " + title).split()}
    if asked and not (asked & available):
        return "evidence-unrelated-to-question"
    if unsupported_names(question, excerpt, title, answer):
        return "question-detail-not-in-evidence"
    # A year named in the question must come from the evidence or the article subject.
    for year in re.findall(r"\b(1[0-9]{3}|20[0-9]{2})\b", fold(question)):
        if year not in fold(excerpt + " " + title).split():
            return "question-year-not-in-evidence"
    return None
