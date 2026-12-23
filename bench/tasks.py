"""Real-life chores, each with the names a person would want.

``want`` is the full answer key. The benchmark plays the person: it renames files in the
listed order until the tool gets all the others right.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from takeahint.facts import Facts
from takeahint.readers import Reading


@dataclass
class Task:
    name: str
    files: list[Facts]
    want: dict[str, str]  # only files that should change
    tags: Sequence[str] = field(default_factory=tuple)


def F(
    path: str,
    lines: Sequence[str] = (),
    *,
    modified: str = "2026-06-15 10:00",
    taken: str = "",
    sent: str = "",
    **fields: str,
) -> Facts:
    dates = {k: datetime.fromisoformat(v) for k, v in (("taken", taken), ("sent", sent)) if v}
    reading = Reading(list(lines), dict(fields), dates)
    return Facts(path, datetime.fromisoformat(modified), 1000, None, _reading=reading)


def T(name: str, rows: Sequence[tuple[Facts, str | None]], *tags: str) -> Task:
    files = [f for f, _ in rows]
    return Task(name, files, {f.path: n for f, n in rows if n is not None}, tags)


BILLS = [
    ("PG&E", "March 4, 2026", "$84.12"), ("Comcast", "April 2, 2026", "$1,070.00"),
    ("City Water", "May 12, 2026", "$33.90"), ("State Farm", "May 30, 2026", "$212.45"),
    ("T-Mobile", "June 1, 2026", "$95.00"),
]  # fmt: skip


def bill(i: int, who: str, when: str, much: str) -> Facts:
    return F(f"scan{i:04}.pdf", [
        who, "Your monthly statement", f"Account number: 88{i}1-{i}20",
        f"Statement date: {when}  Page 1 of 2", "Previous balance $12.00", f"Amount due: {much}",
        "Please pay by the end of the month",
    ])  # fmt: skip


def iso(when: str) -> str:
    return datetime.strptime(when, "%B %d, %Y").strftime("%Y-%m-%d")


LETTER = F("letter to grandma.docx", ["Dear Grandma", "Thank you for the sweater"])

SONGS = [
    ("Neon Tide", "Night Drive", "(Official Video)"), ("The Low Lamps", "Paper Boats", "(Official Audio)"),
    ("Ana Reyes", "Sol y Mar", "(Lyrics)"), ("Kid Comet", "1999", "(Official Video)"),
    ("Oak & Ash", "Don't Wait Up", "(Live)"),
]  # fmt: skip

SHOTS = [("2026-07-04 18:22:10", 2041), ("2026-07-04 18:25:41", 2042), ("2026-07-05 09:10:02", 2045),
         ("2026-07-06 12:00:59", 2050), ("2026-07-06 12:01:30", 2051)]  # fmt: skip

HOMEWORK = [
    ("Biology", "Cell Structure Lab", "Sam Lee"), ("World History", "Fall of Rome Essay", "Sam Lee"),
    ("Biology", "Mitosis Worksheet", "Sam Lee"), ("Algebra 2", "Problem Set 7", "Sam Lee"),
    ("English", "Gatsby Chapter 3 Notes", "Sam Lee"),
]  # fmt: skip


def tasks() -> list[Task]:
    out: list[Task] = []
    add = out.append

    # Paper -----------------------------------------------------------------------------
    add(T("bills: date, company, amount", [
        (bill(i, *b), f"{iso(b[1])} {b[0]} {b[2].replace(',', '')}.pdf") for i, b in enumerate(BILLS, 1)
    ] + [(LETTER, None)], "inside"))
    add(T("bills: company and month", [
        (bill(i, *b), f"{b[0]} {iso(b[1])[:7]}.pdf") for i, b in enumerate(BILLS, 1)
    ], "inside"))
    add(T("bills: company - Month Year", [
        (bill(i, *b), f"{b[0]} - {b[1].split()[0]} 2026.pdf") for i, b in enumerate(BILLS, 1)
    ], "inside"))
    add(T("bills into a folder per month", [
        (bill(i, *b), f"Bills/{iso(b[1])[:7]}/scan{i:04}.pdf") for i, b in enumerate(BILLS, 1)
    ], "inside", "move"))
    invoices = [(1042, "Harbor Supplies"), (1043, "Lumen Studio"), (1051, "Bright Bakery"), (1060, "J. Ortiz Plumbing")]
    add(T("invoices: number and client", [
        (F(f"document({i}).pdf", ["INVOICE", f"Invoice no. {n}", f"Bill to: {c}", "Total $400.00"]), f"Invoice {n} - {c}.pdf")
        for i, (n, c) in enumerate(invoices)
    ], "inside"))
    add(T("invoices: label on the line above", [
        (F(f"download-{i}.pdf", ["Lumen Studio", "Invoice number", f"INV-{n}", "Client", c, "Total", "$90.00"]), f"{c} INV-{n}.pdf")
        for i, (n, c) in enumerate(invoices)
    ], "inside"))
    papers = [
        ("2203.10441", "Sparse Maps of the Seafloor", "Ines Duarte", 2022), ("2105.00012", "Folding Paper Wings", "Karl Moe", 2021),
        ("1911.08800", "A Quiet Theory of Noise", "Priya Nair", 2019), ("2301.04567", "Learning to Wait", "Tom Achterberg", 2023),
    ]  # fmt: skip
    add(T("papers: author year title", [
        (F(f"{i}.pdf", [t, a, f"Published in {y}"], title=t, author=a), f"{a.split()[-1]} {y} - {t}.pdf") for i, t, a, y in papers
    ], "inside"))
    add(T("statements: old name has the date, US style", [
        (F(f"eStmt_{m:02}-{d:02}-2026.pdf"), f"2026-{m:02}-{d:02} statement.pdf") for m, d in ((1, 5), (2, 14), (3, 30), (4, 8))
    ], "name"))
    add(T("receipts: shop and total", [
        (F(f"receipt_{i}.pdf", [s.upper(), "123 Main St", "Milk  $3.20", f"TOTAL  ${t}", "Visa ending 9911"]), f"{s} {t}.pdf")
        for i, (s, t) in enumerate((("Corner Market", "18.40"), ("Hardware Hut", "7.25"), ("Noodle Bar", "31.00"), ("Pet Place", "54.99")))
    ], "inside"))

    # School ----------------------------------------------------------------------------
    add(T("homework: class - title", [
        (F(f"Untitled document ({i}).docx", [s, t, f"by {n}"]), f"{s} - {t}.docx") for i, (s, t, n) in enumerate(HOMEWORK)
    ], "inside"))
    add(T("homework: hand-in format", [
        (F(f"Untitled document ({i}).docx", [n, s, t]), f"{n.split()[1]}_{n.split()[0]}_{t.replace(' ', '')}.docx")
        for i, (s, t, n) in enumerate(HOMEWORK)
    ], "inside"))
    add(T("homework into class folders", [
        (F(f"hw{i}.docx", [s, t]), f"School/{s}/hw{i}.docx") for i, (s, t, _) in enumerate(HOMEWORK)
    ], "inside", "move"))
    add(T("one class into its folder, others stay", [
        (F("lab writeup.docx", ["Biology", "Cell structure lab"]), "Biology/lab writeup.docx"),
        (F("worksheet 4.pdf", ["Biology period 3", "Mitosis"]), "Biology/worksheet 4.pdf"),
        (F("genetics.pdf", ["Honors Biology", "Punnett squares"]), "Biology/genetics.pdf"),
        (F("essay.docx", ["World History", "The fall of Rome"]), None),
        (F("pset.pdf", ["Algebra 2", "Factor each expression"]), None),
        (F("enzymes.docx", ["Notes for biology", "Enzymes lower the activation energy"]), "Biology/enzymes.docx"),
        (F("gatsby.docx", ["English", "The green light"]), None),
    ], "inside", "move"))
    add(T("downloads from one site into a folder", [
        (F("syllabus.pdf", site="classroom.example.com"), "School/syllabus.pdf"),
        (F("unit 2 slides.pptx", site="classroom.example.com"), "School/unit 2 slides.pptx"),
        (F("reading list.pdf", site="classroom.example.com"), "School/reading list.pdf"),
        (F("setup.exe", site="tools.example.org"), None), (F("map.pdf", site="parks.example.org"), None),
        (F("rubric.docx", site="classroom.example.com"), "School/rubric.docx"), (F("tickets.pdf"), None),
    ], "origin", "move"))
    lectures = ["Intro", "Supply and Demand", "Elasticity", "Market Failure"]
    add(T("lectures: strip course code", [
        (F(f"ECON101_Lecture{i:02}_{t.replace(' ', '')}.pdf"), f"Lecture {i:02}.pdf") for i, t in enumerate(lectures, 1)
    ], "name"))
    add(T("lectures: number first", [
        (F(f"ECON 101 - {t} - Lecture {i}.pdf"), f"{i:02} {t}.pdf") for i, t in enumerate(lectures, 1)
    ], "name"))

    # Music -----------------------------------------------------------------------------
    add(T("songs: drop the video junk", [
        (F(f"{a} - {s} {j}.mp3"), f"{a} - {s}.mp3") for a, s, j in SONGS
    ], "name"))
    add(T("songs: title by artist", [
        (F(f"{a} - {s} {j}.mp3"), f"{s} by {a}.mp3") for a, s, j in SONGS
    ], "name"))
    add(T("songs: from tags", [
        (F(f"track_{i * 37}.mp3", artist=a, title=s, album="Mix", track=str(i)), f"{i:02} {a} - {s}.mp3")
        for i, (a, s, _) in enumerate(SONGS, 1)
    ], "tags"))
    add(T("songs into artist folders", [
        (F(f"{s}.mp3", artist=a, title=s), f"{a}/{s}.mp3") for a, s, _ in SONGS
    ], "tags", "move"))
    add(T("beat exports: tidy versions", [
        (F(f"{n}_v{v}_FINAL_{b}bpm.wav"), f"{n.replace('_', ' ').title()} ({b} bpm).wav")
        for n, v, b in (("night_ride", 3, 92), ("glass", 1, 140), ("slow_burn", 12, 76), ("cold_open", 2, 120))
    ], "name"))

    # Photos ----------------------------------------------------------------------------
    add(T("photos: date taken", [
        (F(f"IMG_{n}.jpg", taken=t), f"{t[:10]} {n}.jpg") for t, n in SHOTS
    ], "tags"))
    add(T("photos: trip name and count", [
        (F(f"IMG_{n}.jpg", taken=t), f"Tahoe {i}.jpg") for i, (t, n) in enumerate(SHOTS, 1)
    ], "count"))
    add(T("photos: trip name, two digits", [
        (F(f"IMG_{n}.jpg", taken=t), f"tahoe-{i:02}.jpg") for i, (t, n) in enumerate(SHOTS, 1)
    ], "count"))
    add(T("photos into year/month folders", [
        (F(f"IMG_{n}.jpg", taken=t), f"2026/{t[5:7]}/IMG_{n}.jpg")
        for t, n in (("2026-07-04 18:22:10", 1), ("2026-08-11 09:00:00", 2), ("2026-10-02 10:10:10", 3), ("2026-12-25 08:00:00", 4))
    ], "tags", "move"))
    add(T("screenshots: shorter", [
        (F(f"Screenshot 2026-0{m}-1{d} 14{s}210.png"), f"shot 0{m}-1{d}.png") for m, d, s in ((3, 1, 1), (4, 5, 2), (5, 9, 3), (7, 2, 4))
    ], "name"))
    add(T("recordings: readable date", [
        (F(f"Recording 2026{m:02}{d:02}_{h}3015.mp4"), f"{mon} {d} 2026.mp4")
        for m, mon, d, h in ((9, "Sep", 18, 23), (10, "Oct", 2, 15), (11, "Nov", 27, 11), (12, "Dec", 5, 10))
    ], "name"))
    add(T("only the holiday photos move", [
        (F("IMG_1.jpg", taken="2026-07-04 10:00", camera="Phone"), "Tahoe/IMG_1.jpg"),
        (F("IMG_2.jpg", taken="2026-07-05 11:00", camera="Phone"), "Tahoe/IMG_2.jpg"),
        (F("IMG_3.jpg", taken="2026-07-09 12:00", camera="Phone"), "Tahoe/IMG_3.jpg"),
        (F("IMG_4.jpg", taken="2026-02-01 12:00", camera="Phone"), None),
        (F("IMG_5.jpg", taken="2026-03-01 12:00", camera="Phone"), None),
        (F("IMG_6.jpg", taken="2026-03-14 12:00", camera="Phone"), None),
        (F("IMG_7.jpg", taken="2026-07-11 12:00", camera="Phone"), "Tahoe/IMG_7.jpg"),
        (F("IMG_8.jpg", taken="2026-05-14 12:00", camera="Phone"), None),
    ], "tags", "move"))

    # Everyday names ----------------------------------------------------------------------
    names = ["Meeting Notes", "Budget Plan", "Team Offsite Ideas", "Q3 Goals"]
    add(T("spaces to dashes, lower case", [(F(f"{n}.md"), f"{n.lower().replace(' ', '-')}.md") for n in names], "name"))
    add(T("underscores to spaces", [
        (F(f"{n}.stl"), f"{n.replace('_', ' ')}.stl") for n in ("wheel_mount_left", "seat_post", "battery_box_lid", "axle_clamp")
    ], "name"))
    add(T("add a prefix", [(F(f"{n}.md"), f"2026 {n}.md") for n in names], "name"))
    add(T("add a suffix", [(F(f"part{n}.stl"), f"part{n} v2.stl") for n in "ABCDE"], "name"))
    add(T("remove copy marks", [
        (F(f"{n} ({i}).pdf"), f"{n}.pdf") for i, n in enumerate(("Permission slip", "Bus schedule", "Lunch menu", "Swim times"), 1)
    ], "name"))
    add(T("remove 'Copy of'", [(F(f"Copy of {n}.docx"), f"{n}.docx") for n in names], "name"))
    add(T("pad episode numbers", [(F(f"Episode {n}.mkv"), f"Episode {n:02}.mkv") for n in (1, 2, 3, 9, 10, 11)], "name"))
    shows = [(1, 1, "Pilot"), (1, 2, "The Long Hall"), (1, 3, "Ice"), (2, 1, "Return of the Kite"), (2, 10, "End")]
    add(T("episodes: clean release names", [
        (F(f"Harbor.Lights.S{s:02}E{e:02}.{t.replace(' ', '.')}.1080p.WEB.mkv"), f"Harbor Lights - S{s:02}E{e:02} - {t}.mkv")
        for s, e, t in shows
    ], "name"))
    people = [("Maya", "Okafor"), ("Leo", "Brandt"), ("Sofia", "Marin"), ("Wei", "Zhang")]
    add(T("last name first", [(F(f"{a} {b} form.pdf"), f"{b}, {a}.pdf") for a, b in people], "name"))
    add(T("resumes: name from the page", [
        (F(f"resume ({i}).pdf", [f"{a} {b}", f"{a.lower()}@example.com", "Experience"]), f"{b}_{a}_Resume.pdf")
        for i, (a, b) in enumerate(people)
    ], "inside"))

    # Mail ------------------------------------------------------------------------------
    mails = [("Dana Cole", "Re: lease renewal", "2026-02-03 09:12"), ("Swim Club", "Meet results", "2026-02-10 20:00"),
             ("Dana Cole", "Keys", "2026-03-01 08:00"), ("Library", "Book due soon", "2026-03-04 07:30")]  # fmt: skip
    add(T("saved mail: date sender subject", [
        (F(f"message{i}.eml", sender=w, subject=s, sent=d), f"{d[:10]} {w} - {s.replace('Re: ', 'Re - ')}.eml")
        for i, (w, s, d) in enumerate(mails)
    ], "tags"))

    # Sorting by kind ---------------------------------------------------------------------
    add(T("installers out of the way", [
        (F("setup_editor_2.1.exe"), "Installers/setup_editor_2.1.exe"), (F("driver-x64.exe"), "Installers/driver-x64.exe"),
        (F("gamelauncher.exe"), "Installers/gamelauncher.exe"), (F("tax form.pdf"), None), (F("cat.jpg"), None),
        (F("chat-client.exe"), "Installers/chat-client.exe"), (F("todo.txt"), None),
    ], "move"))
    add(T("invoices among other PDFs", [
        (F("a1.pdf", ["Invoice", "Harbor Supplies", "Total $20.00"]), "Invoices/a1.pdf"),
        (F("scan 7.pdf", ["Lumen Studio", "INVOICE 88", "Total $41.00"]), "Invoices/scan 7.pdf"),
        (F("manual.pdf", ["Coffee machine", "Before first use"]), None), (F("tickets.pdf", ["Gate 4", "Row F"]), None),
        (F("z.pdf", ["Bright Bakery", "Invoice for catering"]), "Invoices/z.pdf"), (F("menu.pdf", ["Lunch", "Soup"]), None),
    ], "inside", "move"))
    return out
