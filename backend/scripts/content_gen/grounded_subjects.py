"""Well-known Wikipedia subjects used to seed discovery for each category.

Entries only name an article. Every fact is read from the retrieved article.
"Work > Person" reads facts from the work and pictures a person tied to it,
because posters and club crests are rarely free to reuse.
"""

from __future__ import annotations

_RAW: dict[str, str] = {
    "bollywood": """Amitabh Bachchan|Shah Rukh Khan|Aamir Khan|Salman Khan|Hrithik Roshan|Akshay Kumar|Ajay Devgn|Ranbir Kapoor|
Ranveer Singh|Deepika Padukone|Priyanka Chopra|Kareena Kapoor|Katrina Kaif|Alia Bhatt|Madhuri Dixit|Kajol|Vidya Balan|
Sridevi|Rekha|Hema Malini|Rajesh Khanna|Dharmendra|Dev Anand|Raj Kapoor|Dilip Kumar|Rishi Kapoor|Anil Kapoor|
Jackie Shroff|Sunny Deol|Sanjay Dutt|Saif Ali Khan|Shahid Kapoor|Ayushmann Khurrana|Rajkummar Rao|Vicky Kaushal|
Kartik Aaryan|Varun Dhawan|Sidharth Malhotra|Tiger Shroff|Nawazuddin Siddiqui|Irrfan Khan|Pankaj Tripathi|
Manoj Bajpayee|Naseeruddin Shah|Om Puri|Rani Mukerji|Juhi Chawla|Karisma Kapoor|Tabu (actress)|Taapsee Pannu|
Kriti Sanon|Kiara Advani|Shraddha Kapoor|Anushka Sharma|Kangana Ranaut|Aishwarya Rai Bachchan|Bhumi Pednekar|
Sonam Kapoor|Parineeti Chopra|Yami Gautam|Lata Mangeshkar|Asha Bhosle|Kishore Kumar|Arijit Singh|Shreya Ghoshal|
Sonu Nigam|A. R. Rahman|Kumar Sanu|Udit Narayan|Alka Yagnik|Neha Kakkar|Badshah (rapper)|Jubin Nautiyal|
Sanjay Leela Bhansali|Karan Johar|Rohit Shetty|Yash Chopra|Rajkumar Hirani|Anurag Kashyap|Zoya Akhtar|Farhan Akhtar|
Govinda (actor)|Paresh Rawal|Anupam Kher|Boman Irani|John Abraham|Arjun Kapoor|Emraan Hashmi|Bobby Deol|Suniel Shetty|
Raveena Tandon|Shilpa Shetty|Preity Zinta|Waheeda Rehman|Sholay > Amitabh Bachchan|
Dilwale Dulhania Le Jayenge > Shah Rukh Khan|Lagaan > Aamir Khan|Dangal (2016 film) > Aamir Khan|3 Idiots > Aamir Khan|
Gully Boy > Ranveer Singh|Queen (2013 film) > Kangana Ranaut|Barfi! > Ranbir Kapoor|Chak De! India > Shah Rukh Khan|
Krrish > Hrithik Roshan|Bajrangi Bhaijaan > Salman Khan|Padmaavat > Deepika Padukone|
Devdas (2002 Hindi film) > Sanjay Leela Bhansali|Zindagi Na Milegi Dobara > Zoya Akhtar|Andhadhun > Ayushmann Khurrana|
Jawan (film) > Shah Rukh Khan|Stree (2018 film) > Shraddha Kapoor|Kabir Singh > Shahid Kapoor|
Uri: The Surgical Strike > Vicky Kaushal|Taare Zameen Par > Aamir Khan|Om Shanti Om > Deepika Padukone|
Kuch Kuch Hota Hai > Karan Johar|Bajirao Mastani > Ranveer Singh|Jab We Met > Kareena Kapoor|
Kal Ho Naa Ho > Preity Zinta|Dhoom 2 > Hrithik Roshan|Hera Pheri (2000 film) > Paresh Rawal|
Munna Bhai M.B.B.S. > Sanjay Dutt|Rockstar (2011 film) > Ranbir Kapoor|Yeh Jawaani Hai Deewani > Deepika Padukone|
Animal (2023 Indian film) > Ranbir Kapoor|Pathaan (film) > Deepika Padukone|Gadar: Ek Prem Katha > Sunny Deol|
Hum Aapke Hain Koun..! > Madhuri Dixit|Mother India > Nargis|Mughal-e-Azam > Dilip Kumar|The Lunchbox > Irrfan Khan|
Article 15 (film) > Ayushmann Khurrana|Drishyam (2015 film) > Ajay Devgn|Chhichhore > Sushant Singh Rajput|
12th Fail > Vikrant Massey|
""",
    "tv-serials": """Anupamaa > Rupali Ganguly|Yeh Rishta Kya Kehlata Hai > Hina Khan|Kahaani Ghar Ghar Kii > Sakshi Tanwar|
Kasautii Zindagii Kay (2001 TV series) > Cezanne Khan|Ramayan (1987 TV series) > Arun Govil|
Mahabharat (1988 TV series) > Mukesh Khanna|Mahabharat (2013 TV series) > Saurabh Raj Jain|Shaktimaan > Mukesh Khanna|
Taarak Mehta Ka Ooltah Chashmah > Dilip Joshi|Balika Vadhu > Avika Gor|Jodha Akbar > Rajat Tokas|
Iss Pyaar Ko Kya Naam Doon? > Barun Sobti|Naagin (2015 TV series) > Mouni Roy|Kumkum Bhagya > Shabir Ahluwalia|
Yeh Hai Mohabbatein > Divyanka Tripathi|Diya Aur Baati Hum > Anas Rashid|Sasural Simar Ka > Dipika Kakar|
Saath Nibhaana Saathiya > Giaa Manek|Uttaran > Tina Datta|Bade Achhe Lagte Hain > Ram Kapoor|
Pavitra Rishta > Sushant Singh Rajput|Kaun Banega Crorepati > Amitabh Bachchan|
Bigg Boss (Hindi TV series) > Salman Khan|The Kapil Sharma Show > Kapil Sharma|Indian Idol > Shreya Ghoshal|
Jhalak Dikhhla Jaa > Madhuri Dixit|Comedy Nights with Kapil > Kapil Sharma|C.I.D. (Indian TV series) > Shivaji Satam|
Byomkesh Bakshi (1993 TV series) > Rajit Kapur|Sarabhai vs Sarabhai > Satish Shah|
Khichdi (2002 TV series) > Supriya Pathak|Office Office > Pankaj Kapur|Buniyaad > Alok Nath|
Malgudi Days (TV series) > Shankar Nag|Chandrakanta (1994 TV series) > Shikha Swaroop|
Devon Ke Dev...Mahadev > Mohit Raina|Siya Ke Ram > Madirakshi Mundle|RadhaKrishn > Sumedh Mudgalkar|
Porus (TV series) > Laksh Lalwani|Chakravartin Ashoka Samrat > Siddharth Nigam|Kundali Bhagya > Dheeraj Dhoopar|
Yeh Hai Chahatein > Abrar Qazi|Ghum Hai Kisikey Pyaar Meiin > Ayesha Singh|Imlie > Sumbul Touqeer Khan|
Kasamh Se > Ram Kapoor|Kkusum > Nausheen Ali Sardar|
Kahaani Hamaaray Mahaabhaarat Ki > Ronit Roy|Pratigya (TV series) > Pooja Gor|
Punar Vivaah – Zindagi Milegi Dobara > Karan Singh Grover|Dill Mill Gayye > Karan Singh Grover|
Miley Jab Hum Tum > Mohit Sehgal|Hip Hip Hurray (TV series) > Purab Kohli|Dekh Bhai Dekh > Shekhar Suman|
Shriman Shrimati > Jatin Kanakia|Karamchand > Pankaj Kapur|Chanakya (TV series) > Chandraprakash Dwivedi|
The Sword of Tipu Sultan > Sanjay Khan|Mirzapur (TV series) > Pankaj Tripathi|Panchayat (TV series) > Jitendra Kumar|
Scam 1992 > Pratik Gandhi|Sacred Games (TV series) > Nawazuddin Siddiqui|
The Family Man (Indian TV series) > Manoj Bajpayee|Kota Factory > Jitendra Kumar|Aarya (TV series) > Sushmita Sen|
Delhi Crime > Shefali Shah|Gullak > Jameel Khan|Paatal Lok > Jaideep Ahlawat|Farzi > Shahid Kapoor|
Heeramandi > Manisha Koirala|Rocket Boys (TV series) > Jim Sarbh|Asur (TV series) > Arshad Warsi|
Made in Heaven (TV series) > Sobhita Dhulipala|Taaza Khabar > Bhuvan Bam|Special Ops (TV series) > Kay Kay Menon|
Criminal Justice (Indian TV series) > Vikrant Massey|Jassi Jaissi Koi Nahin > Mona Singh|
Shararat (TV series) > Farida Jalal|Ekta Kapoor|Ronit Roy|Ram Kapoor|Hina Khan|Jennifer Winget|
Karan Kundrra|Tejasswi Prakash|Sidharth Shukla|Nakuul Mehta|Surbhi Chandna|Harshad Chopda|Erica Fernandes|
Rubina Dilaik|Shweta Tiwari|Aamna Sharif|Vivian Dsena|Disha Vakani|Sumona Chakravarti|Mandar Chandwadkar|
Aditya Srivastava|Dayanand Shetty|Surekha Sikri|Neena Gupta|Ratna Pathak Shah|Supriya Pilgaonkar|Sachin Pilgaonkar|
Renuka Shahane|Pallavi Joshi|Alok Nath|Puneet Issar|Nitish Bharadwaj|Gajendra Chauhan|Sourabh Raaj Jain|Shaheer Sheikh|
Faisal Khan (dancer)|Fear Factor: Khatron Ke Khiladi > Rohit Shetty|Dance India Dance > Mithun Chakraborty|
MasterChef India – Hindi > Sanjeev Kapoor|Aap Ki Adalat > Rajat Sharma|Crime Patrol (TV series) > Anup Soni|
Bhabi Ji Ghar Par Hai! > Aasif Sheikh|Chidiya Ghar > Rajendra Gupta|Yeh Un Dinon Ki Baat Hai > Randeep Rai|
Baalveer > Dev Joshi|Aladdin – Naam Toh Suna Hoga > Siddharth Nigam|Baalveer Returns > Debattama Saha|
Shrimad Ramayan > Sujay Reu|Dhruv Tara – Samay Sadi Se Pare > Ishaan Dhawan|Yeh Hai Mohabbatein > Karan Patel|
""",
    "mythology": """Rama|Sita|Hanuman|Lakshmana|Ravana|Bharata (Ramayana)|Dasharatha|Kaikeyi|Kumbhakarna|Vibhishana|Indrajit|Jatayu|
Sugriva|Vali (Ramayana)|Angada|Jambavan|Valmiki|Vishvamitra|Vasishtha|Parashurama|Shabari|Ahalya|Mandodari|
Lava (Ramayana)|Kusha (Ramayana)|Krishna|Arjuna|Karna|Bhishma|Drona|Yudhishthira|Bhima|Draupadi|Duryodhana|Kunti|
Gandhari|Dhritarashtra|Shakuni|Abhimanyu|Ekalavya|Ghatotkacha|Ashwatthama|Vidura|Vyasa|Balarama|Radha|Rukmini|
Satyabhama|Subhadra|Kamsa|Jarasandha|Shishupala|Shiva|Parvati|Ganesha|Kartikeya|Vishnu|Lakshmi|Saraswati|Brahma|Durga|
Kali|Indra|Agni|Varuna|Vayu|Surya|Yama|Kubera|Nandi (bull)|Garuda|Shesha|Vasuki|Airavata|Kamadhenu|Narada|Daksha|
Sati (Hindu goddess)|Ganga (goddess)|Yamuna in Hinduism|Narasimha|Vamana|Varaha|Matsya|Kurma|Kalki|Prahlada|
Hiranyakashipu|Dhruva|Mahabali|Markandeya|Mohini|Dhanvantari|Samudra Manthan|Amrita|Sudarshana Chakra|Trishula|
Kurukshetra War|Bhagavad Gita|Ramayana|Mahabharata|Savitri and Satyavan|Nala|Damayanti|Harishchandra|Shakuntala|
Dushyanta|Nachiketa|Agastya|Durvasa|Bhrigu|Dattatreya|Ayyappan|Jagannath|Vithoba|Murugan|Meenakshi|Kamakhya|
Annapurna (goddess)|Kamadeva|Rati|Chandra|Shani|Rahu|Navagraha|Mount Kailash|Ayodhya|Dwarka|Lanka|Pushpaka Vimana|
Swayamvara|Ashvamedha|Mahishasura|Shumbha and Nishumbha|Bhasmasura|Gajendra Moksha|Kaliya|Putana|Govardhan Hill|
Yashoda|Devaki|Sudama|Akrura|Uddhava|Barbarika|Shikhandi|Dhrishtadyumna|Kripa|Nakula|Sahadeva|Ulupi|Chitrāngadā|Iravan|
Parikshit|Janamejaya|Shantanu|Satyavati|Amba (Mahabharata)|Urmila|Guha (Ramayana)|Shurpanakha|Maricha|Tataka|Sampati|
Nala (Ramayana)|Tara (Ramayana)|Bhagiratha|Sagara (Vedic king)|
""",
    "cricket": """Sachin Tendulkar|MS Dhoni|Virat Kohli|Rohit Sharma|Kapil Dev|Sunil Gavaskar|Rahul Dravid|Sourav Ganguly|VVS Laxman|
Anil Kumble|Virender Sehwag|Yuvraj Singh|Harbhajan Singh|Zaheer Khan|Gautam Gambhir|Jasprit Bumrah|Ravindra Jadeja|
Ravichandran Ashwin|Hardik Pandya|Shikhar Dhawan|KL Rahul|Rishabh Pant|Shubman Gill|Mohammed Shami|Mohammed Siraj|
Suryakumar Yadav|Yashasvi Jaiswal|Shreyas Iyer|Kuldeep Yadav|Yuzvendra Chahal|Axar Patel|Sanju Samson|
Bhuvneshwar Kumar|Ishant Sharma|Cheteshwar Pujara|Ajinkya Rahane|Rinku Singh (cricketer)|Arshdeep Singh|Tilak Varma|
Abhishek Sharma|Mohammad Azharuddin|Ravi Shastri|Javagal Srinath|Irfan Pathan|Suresh Raina|Dinesh Karthik|Ajay Jadeja|
Navjot Singh Sidhu|Gundappa Viswanath|Bishan Singh Bedi|Mohinder Amarnath|Mithali Raj|Jhulan Goswami|Harmanpreet Kaur|
Smriti Mandhana|Shafali Verma|Jemimah Rodrigues|Deepti Sharma|Richa Ghosh|Renuka Singh Thakur|Donald Bradman|
Viv Richards|Brian Lara|Shane Warne|Wasim Akram|Ricky Ponting|Muttiah Muralitharan|Jacques Kallis|AB de Villiers|
Chris Gayle|Kumar Sangakkara|Mahela Jayawardene|Glenn McGrath|Adam Gilchrist|Steve Smith (cricketer)|Joe Root|
Kane Williamson|Ben Stokes|Pat Cummins|David Warner (cricketer)|Babar Azam|Rashid Khan|Andre Russell|Kieron Pollard|
Lasith Malinga|Dale Steyn|James Anderson (cricketer)|Kevin Pietersen|Andrew Flintoff|Ian Botham|Garfield Sobers|
Shaun Pollock|Brendon McCullum|Jos Buttler|Travis Head|Glenn Maxwell|Mitchell Starc|Kagiso Rabada|Sunil Narine|
Faf du Plessis|Ellyse Perry|Meg Lanning|Alyssa Healy|Eden Gardens|Wankhede Stadium|M. A. Chidambaram Stadium|
M. Chinnaswamy Stadium|Narendra Modi Stadium|Lord's|Melbourne Cricket Ground|The Oval|Sydney Cricket Ground|
Arun Jaitley Stadium|1983 Cricket World Cup final > Kapil Dev|2011 Cricket World Cup final > MS Dhoni|
2007 ICC World Twenty20 final > MS Dhoni|2024 Men's T20 World Cup final > Virat Kohli|
2025 Women's Cricket World Cup final > Harmanpreet Kaur|2025 ICC Champions Trophy final > Rohit Sharma|
2013 ICC Champions Trophy final > MS Dhoni|Australian cricket team in India in 2000–01 > VVS Laxman|
Chennai Super Kings > MS Dhoni|Mumbai Indians > Rohit Sharma|Royal Challengers Bengaluru > Virat Kohli|
Kolkata Knight Riders > Gautam Gambhir|Rajasthan Royals > Shane Warne|Sunrisers Hyderabad > David Warner (cricketer)|
Gujarat Titans > Hardik Pandya|Lucknow Super Giants > KL Rahul|Delhi Capitals > Rishabh Pant|
Punjab Kings > Shreyas Iyer|The Ashes|Yorker|Leg before wicket|Cricket ball|Border–Gavaskar Trophy > Allan Border|
Allan Border|Greg Chappell|Curtly Ambrose|Courtney Walsh|Waqar Younis|Shoaib Akhtar|Javed Miandad|Inzamam-ul-Haq|
Arjuna Ranatunga|Sanath Jayasuriya|Shakib Al Hasan|Michael Clarke (cricketer)|
""",
    "football": """Lionel Messi|Cristiano Ronaldo|Pelé|Diego Maradona|Neymar|Kylian Mbappé|Erling Haaland|Zinedine Zidane|Ronaldinho|
Ronaldo (Brazilian footballer)|Johan Cruyff|Franz Beckenbauer|David Beckham|Wayne Rooney|Thierry Henry|
Zlatan Ibrahimović|Luka Modrić|Kevin De Bruyne|Mohamed Salah|Robert Lewandowski|Karim Benzema|Sergio Ramos|
Andrés Iniesta|Xavi (footballer, born 1980)|Gianluigi Buffon|Manuel Neuer|Iker Casillas|Paolo Maldini|Kaká|Luís Figo|
Vinícius Júnior|Jude Bellingham|Lamine Yamal|Harry Kane|Antoine Griezmann|Luis Suárez (Uruguayan footballer)|
Sadio Mané|Virgil van Dijk|Toni Kroos|Gareth Bale|Eden Hazard|Paul Pogba|N'Golo Kanté|Didier Drogba|Samuel Eto'o|
George Weah|Yaya Touré|Frank Lampard|Steven Gerrard|Paul Scholes|Ryan Giggs|Eric Cantona|Dennis Bergkamp|Arsène Wenger|
Alex Ferguson|Pep Guardiola|José Mourinho|Jürgen Klopp|Carlo Ancelotti|Diego Simeone|Miroslav Klose|Thomas Müller|
Andrea Pirlo|Francesco Totti|Roberto Baggio|Cafu|Roberto Carlos|Rivaldo|Romário|Eusébio|Lev Yashin|Ferenc Puskás|
Bobby Charlton|Michel Platini|Marco van Basten|Ruud Gullit|Sunil Chhetri|Bhaichung Bhutia|I. M. Vijayan|
Sandesh Jhingan|Gurpreet Singh Sandhu|Lallianzuala Chhangte|P. K. Banerjee|Chuni Goswami|Sailen Manna|Manisha Kalyan|
Bala Devi|Anirudh Thapa|Sahal Abdul Samad|Brandon Fernandes|Marta (footballer)|Megan Rapinoe|Alex Morgan|Mia Hamm|
Aitana Bonmatí|Son Heung-min|Rodri (footballer, born 1996)|Bukayo Saka|Phil Foden|Pedri|Cole Palmer|Declan Rice|
Bruno Fernandes|Trent Alexander-Arnold|Alisson Becker|Thibaut Courtois|Camp Nou|Santiago Bernabéu Stadium|Old Trafford|
Anfield|Wembley Stadium|Maracanã Stadium|San Siro|Salt Lake Stadium|Estadio Azteca|Allianz Arena|Emirates Stadium|
2022 FIFA World Cup final > Lionel Messi|2018 FIFA World Cup final > Kylian Mbappé|
2014 FIFA World Cup final > Mario Götze|2010 FIFA World Cup final > Andrés Iniesta|
2006 FIFA World Cup final > Zinedine Zidane|2002 FIFA World Cup final > Ronaldo (Brazilian footballer)|
1986 FIFA World Cup > Diego Maradona|1970 FIFA World Cup > Pelé|1966 FIFA World Cup final > Geoff Hurst|
UEFA Euro 2016 final > Cristiano Ronaldo|UEFA Euro 2024 final > Lamine Yamal|
2005 UEFA Champions League final > Steven Gerrard|1999 UEFA Champions League final > Ole Gunnar Solskjær|
2015–16 Leicester City F.C. season > Jamie Vardy|2003–04 Arsenal F.C. season > Arsène Wenger|
FC Barcelona > Lionel Messi|Real Madrid CF > Alfredo Di Stéfano|Manchester United F.C. > Alex Ferguson|
Liverpool F.C. > Bill Shankly|Paris Saint-Germain FC > Kylian Mbappé|Inter Miami CF > Lionel Messi|
Al Nassr FC > Cristiano Ronaldo|Mohun Bagan Super Giant > Salt Lake Stadium|
Kerala Blasters FC > Jawaharlal Nehru Stadium (Kochi)|India national football team > Sunil Chhetri|
Offside (association football)|Penalty kick (association football)|FIFA World Cup Trophy|
Ballon d'Or > Stanley Matthews|Goal of the Century > Diego Maradona|Tiki-taka > Pep Guardiola|
Panenka (penalty kick) > Antonín Panenka|Bicycle kick|Jawaharlal Nehru Stadium (Kochi)|
Jawaharlal Nehru Stadium (Delhi)|
""",
    "indian-foods": """Biryani|Hyderabadi biryani|Dosa (food)|Masala dosa|Idli|Sambar (dish)|Vada (food)|Medu vada|Uttapam|Pongal (dish)|
Appam|Puttu|Rasam (dish)|Bisi bele bath|Mysore pak|Payasam|Avial|Pesarattu|Indian filter coffee|Ragi mudde|Dharwad pedha|
Samosa|Pakora|Chaat|Pani puri|Bhel puri|Sev puri|Dahi vada|Aloo tikki|Pav bhaji|Vada pav|Misal pav|Bhakri|Puran poli|
Modak|Shrikhand|Thalipeeth|Upma|Vindaloo|Bebinca|Xacuti|Solkadhi|Dhokla|Khandvi|Thepla|Fafda|
Undhiyu|Handvo|Gujarati thali|Dal bati|Ghevar|Laal maas|Ker sangri|Butter chicken|Dal makhani|Chole bhature|Rajma|
Paneer tikka|Palak paneer|Shahi paneer|Tandoori chicken|Naan|Paratha|Aloo paratha|Kulcha|Sarson da saag|Makki di roti|
Lassi|Rogan josh|Dum aloo|Kahwah|Gushtaba|Momo (food)|Thukpa|Kachori|Galouti kebab|Awadhi cuisine|Nihari|Haleem|
Seekh kebab|Kadhi|Khichdi|Litti (cuisine)|Sattu|Thekua|Rasgulla|Sandesh (confectionery)|Mishti doi|
Machher jhol|Shorshe ilish|Luchi|Kathi roll|Chhena poda|Pakhala|Thali|Jalebi|Imarti|Gulab jamun|Kaju katli|Laddu|Barfi|
Kheer|Phirni|Rabri|Kulfi|Gajar ka halwa|Soan papdi|Malpua|Petha|Chikki|Falooda|Masala chai|Thandai|Jal-jeera|
Aam panna|Ghee|Paneer|Asafoetida|Garam masala|Panch phoron|Tandoor|South Asian pickle|Papadum|Raita|Chutney|
Mango pickle|Roti|Chapati|Puri (food)|Bhatura|Jackfruit|Alphonso mango|Darjeeling tea|Assam tea|Basmati|Saffron|
Cardamom|Black pepper|Turmeric|Sadya|Langar (Sikhism)|Dabbawala|Parotta|Pathiri|Neer dosa|Mangalore buns|
Mangalore bajji|Kori rotti|Hyderabadi haleem|Double ka meetha|Osmania biscuit|Sheer khurma|Kozhukatta|
Adhirasam|Murukku|Banana chips|Kuzhi paniyaram|Curd rice|Lemon rice|Tamarind rice|Mirchi bajji|Dabeli|
Sev (food)|Mathri|Namak para|Gujiya|Peda|Cham cham|Langcha|Sitabhog|Ras malai|Dham|Bal mithai|Sel roti|
Eromba|Bhut jolokia|Pitha|Patrode|Locho|Ghari (sweet)|Mohanthal|Basundi|Zunka|
""",
    "general-knowledge": """Taj Mahal|Qutb Minar|Red Fort|India Gate|Hawa Mahal|Charminar|Gateway of India|Konark Sun Temple|Ajanta Caves|
Ellora Caves|Hampi|Sanchi|Nalanda mahavihara|Brihadisvara Temple|Meenakshi Temple|Golden Temple|Lotus Temple|
Victoria Memorial, Kolkata|Howrah Bridge|Statue of Unity|Mysore Palace|Golconda Fort|Mehrangarh|Cellular Jail|
Jantar Mantar, Jaipur|Khajuraho Group of Monuments|Shore Temple|Rani ki vav|Iron pillar of Delhi|Living root bridge|
Chenab Rail Bridge|Pamban Bridge|Bandra–Worli Sea Link|Ganges|Brahmaputra River|Godavari River|Narmada River|Kaveri|
Chilika Lake|Loktak Lake|Dal Lake|Wular Lake|Sundarbans|Western Ghats|Thar Desert|Rann of Kutch|Kangchenjunga|
Nanda Devi|Anamudi|Valley of Flowers National Park|Kaziranga National Park|Jim Corbett National Park|Gir National Park|
Keibul Lamjao National Park|Andaman and Nicobar Islands|Lakshadweep|Majuli|Bengal tiger|Asiatic lion|Indian rhinoceros|
Indian elephant|Snow leopard|Red panda|Ganges river dolphin|Gharial|King cobra|Indian peafowl|Great hornbill|
Nilgiri tahr|Lion-tailed macaque|Great Indian bustard|Olive ridley sea turtle|Banyan|Sacred fig|Ashoka|Akbar|
Chandragupta Maurya|Chanakya|Shivaji|Rani of Jhansi|Tipu Sultan|Rajaraja I|Krishnadevaraya|Maharana Pratap|
Indus Valley Civilisation|Mohenjo-daro|Harappa|Dholavira|Lothal|Aryabhata|Brahmagupta|Sushruta|Charaka|Kalidasa|
C. V. Raman|Jagadish Chandra Bose|Srinivasa Ramanujan|Homi J. Bhabha|Vikram Sarabhai|A. P. J. Abdul Kalam|
Satyendra Nath Bose|Meghnad Saha|Rabindranath Tagore|Satyajit Ray|M. S. Subbulakshmi|Ravi Shankar|Bismillah Khan|
Raja Ravi Varma|Amrita Sher-Gil|Jamsetji Tata|M. Visvesvaraya|Verghese Kurien|E. Sreedharan|Dhyan Chand|Milkha Singh|
P. T. Usha|Neeraj Chopra|Mary Kom|Viswanathan Anand|P. V. Sindhu|Abhinav Bindra|Karnam Malleswari|Chandrayaan-3|
Mars Orbiter Mission|Aryabhata (satellite)|Aditya-L1|Bharatanatyam|Kathakali|Kathak|Odissi|Kuchipudi|Manipuri dance|
Mohiniyattam|Sattriya|Bihu|Onam|Hornbill Festival|Pushkar Fair|Madhubani art|Warli painting|Pattachitra|Sitar|Tabla|
Veena|Shehnai|Mridangam|Santoor|Great Pyramid of Giza|Great Wall of China|Machu Picchu|Petra|Colosseum|Eiffel Tower|
Statue of Liberty|Angkor Wat|Stonehenge|Christ the Redeemer (statue)|Leaning Tower of Pisa|Burj Khalifa|Mount Everest|
K2|Mount Kilimanjaro|Amazon River|Nile|Sahara|Lake Baikal|Dead Sea|Victoria Falls|Angel Falls|Mariana Trench|
Great Barrier Reef|Antarctica|Aurora|Mars|Jupiter|Saturn|Venus|Mercury (planet)|Neptune|Moon|Sun|Milky Way|
Halley's Comet|International Space Station|James Webb Space Telescope|Hubble Space Telescope|Apollo 11|Black hole|
Solar eclipse|Albert Einstein|Isaac Newton|Marie Curie|Galileo Galilei|Charles Darwin|Nikola Tesla|Leonardo da Vinci|
Ada Lovelace|Alan Turing|Rosalind Franklin|Blue whale|Cheetah|Octopus|Honey bee|Emperor penguin|Platypus|Axolotl|
Tardigrade|Giant sequoia|Venus flytrap|Rafflesia|Human heart|DNA|Photosynthesis|Volcano|Earthquake|Rainbow|Lightning|
Rosetta Stone|Mona Lisa|Terracotta Army|Panama Canal|Suez Canal|Trans-Siberian Railway|Chess|Yoga|Kabaddi|
""",
    "kpop": """BTS|Blackpink|Twice|Exo|Seventeen (South Korean band)|Stray Kids|Red Velvet (group)|Aespa|Ive (group)|NewJeans|
Le Sserafim|(G)I-dle|Itzy|Enhypen|Tomorrow X Together|Ateez|NCT 127|NCT Dream|Big Bang (South Korean band)|2NE1|
Girls' Generation|Super Junior|Shinee|Wonder Girls|2PM|Got7|Monsta X|Mamamoo|Winner (band)|IKon|Treasure (band)|Riize|
Zerobaseone|Illit|Kiss of Life (group)|BabyMonster|Boynextdoor|Nmixx|Stayc|Apink|GFriend|Kara (South Korean group)|
F(x) (musical group)|Sistar|Miss A|Infinite (group)|BTOB|SHINee|TVXQ|S.E.S. (group)|H.O.T.|Seo Taiji and Boys|Psy|
Rain (entertainer)|BoA|Lee Hyori|IU (singer)|G-Dragon|Taeyang|Taeyeon|Jungkook|Jimin|V (singer)|RM (musician)|Suga|
J-Hope|Jin (singer)|Jennie (singer)|Lisa (rapper)|Rosé (singer)|Jisoo|Nayeon|Tzuyu|Sana (singer)|Irene (singer)|Seulgi|
Wendy (singer)|Karina (South Korean singer)|Winter (singer)|Jang Won-young|An Yujin|Kim Chaewon|Sakura Miyawaki|Soyeon|
Hwasa|Baekhyun|Kai (entertainer, born 1994)|Chanyeol|Doh Kyung-soo|Taemin|Bang Chan|Felix (rapper)|Hyunjin (singer)|
Hoshi (singer)|Mingyu|Cha Eun-woo|Jackson Wang|BamBam|Jay Park|Sunmi|Chungha|HyunA|Zico (rapper)|Crush (singer)|
Dean (South Korean singer)|Heize|Bibi (singer)|Park Jin-young|Lee Soo-man|Bang Si-hyuk|
Gangnam Style > Psy|Dynamite (BTS song) > BTS|Butter (song) > BTS|Boy with Luv > BTS|Spring Day > BTS|
Ddu-Du Ddu-Du > Blackpink|How You Like That > Blackpink|Pink Venom > Blackpink|
Gee (Girls' Generation song) > Girls' Generation|Growl (song) > Exo|Love Scenario > IKon|Cheer Up (song) > Twice|
TT (song) > Twice|Red Flavor > Red Velvet (group)|Psycho (Red Velvet song) > Red Velvet (group)|
Next Level (Aespa song) > Aespa|Supernova (Aespa song) > Aespa|Super Shy > NewJeans|Ditto (song) > NewJeans|
Love Dive > Ive (group)|God's Menu > Stray Kids|Ring Ding Dong > Shinee|Nobody (Wonder Girls song) > Wonder Girls|
Fantastic Baby > Big Bang (South Korean band)|Cupid (Fifty Fifty song) > Fifty Fifty (group)|Fifty Fifty (group)|
Apt. (song) > Rosé (singer)|Seven (Jungkook song) > Jungkook|Like Crazy (song) > Jimin|
Very Nice > Seventeen (South Korean band)|KCON|Korean Wave|
""",
}

# Words expected in the description or lead of a discovered article for that category.
CATEGORY_CUES: dict[str, tuple[str, ...]] = {
    "bollywood": ("actor", "actress", "film", "singer", "composer", "director", "playback", "lyricist", "cinema", "rapper"),
    "tv-serials": ("actor", "actress", "television", "tv ", "series", "presenter", "host", "comedian", "anchor", "soap"),
    "mythology": ("hindu", "deity", "god", "goddess", "mahabharata", "ramayana", "epic", "mytholog", "sage", "demon", "asura"),
    "cricket": ("cricket",),
    "football": ("football", "soccer"),
    "indian-foods": ("dish", "food", "cuisine", "sweet", "snack", "bread", "curry", "dessert", "drink", "beverage", "spice",
                     "rice", "confection", "chutney", "tea", "fruit", "flatbread", "pancake", "fritter", "kebab", "stew"),
    "general-knowledge": (),
    "kpop": ("k-pop", "singer", "rapper", "boy band", "girl group", "band", "music", "idol", "songwriter", "dancer"),
}


def _parse(raw: str) -> list[tuple[str, str]]:
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for part in raw.replace("\n", "").split("|"):
        article, _, pictured = (piece.strip() for piece in part.partition(" > "))
        if article and article.casefold() not in seen:
            seen.add(article.casefold())
            out.append((article, pictured or article))
    return out


SUBJECTS: dict[str, list[tuple[str, str]]] = {slug: _parse(raw) for slug, raw in _RAW.items()}

# Rotating situations for polls that have no pictured subject.
POLL_THEMES: dict[str, list[str]] = {
    "boys-girls": [
        "group chat habits", "replying late to texts", "splitting the bill", "first date nerves", "college canteen friendships",
        "planning a trip with friends", "borrowing clothes or chargers", "remembering birthdays", "choosing a movie together",
        "apologising after an argument", "online shopping carts", "getting ready to go out", "hostel roommates",
        "office crush etiquette", "long voice notes", "social media stories", "asking for directions", "road trip playlists",
        "sharing food", "keeping secrets", "wedding guest behaviour", "gym buddies", "exam night study groups",
        "gift giving", "being fashionably late", "double texting", "meeting a partner's friends", "sibling rivalries",
        "family video calls", "deciding where to eat", "taking photos for friends", "cancelling plans", "inside jokes",
        "house party hosting", "commuting together", "festival shopping", "handling compliments", "overthinking a message",
        "surprise parties", "sharing passwords or OTT accounts", "rainy day plans", "competitive board games",
        "reconnecting with old friends", "advice versus just listening", "morning routines", "late-night conversations",
        "packing for a weekend", "celebrating small wins",
    ],
}
