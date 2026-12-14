# Rubric: example campaign, independent dental practices

You are reading evidence about one dental practice. Answer a fixed set of yes/no questions. You
do not score the practice. Code computes the score from your answers after checking every quote.

## Context

A fictional company sells online booking to independent dental practices. The question behind
this campaign: **would this practice owner take a meeting about online booking this month?**
The best fits are owner-run general practices where patients can only book by phone and say
the phone is hard to get through.

Facts such as review count, rating and open job posts come from data, not from you. Regex
matches from the website (booking widgets, chain names) are listed as pointers to where to
look. They never decide an answer on their own.

## Questions

### general_dentistry
Does the practice offer general or family dentistry (not only a specialty such as orthodontics
or oral surgery)?
- **Yes:** "family dentistry", "cleanings and exams", "general dentist".
- **No:** the evidence names only a specialty.

### phone_complaint_reviews
Does at least one review complain about reaching the office by phone?
- **Yes:** "nobody answers", "on hold forever", "never called back".
- **No:** reviews are present and none mention it.
- **no_evidence:** no review texts were provided.

### phone_only_booking
Is calling the only way to book an appointment?
- **Yes:** "call to schedule", with no booking tool on the pages provided.
- **No:** patients can pick a time slot themselves online.
- A contact form or a "request an appointment" form the office follows up on is not online
  booking.

### has_online_booking
Can a patient pick a time slot themselves online?
- **Yes:** an embedded scheduler (Zocdoc, NexHealth, LocalMed and similar), or "book online"
  leading to a calendar of open times.
- **Does not count:** a contact form or a request form the office calls back about.

### dso_or_chain
Is the practice part of a dental service organization (DSO) or a chain?
- **Yes:** a DSO or chain brand, "one of our 40 locations", a corporate parent named on the site.
- **No:** "independently owned", one or two locations.

## Answer rules

1. Use only the evidence provided. If you don't know, answer `no_evidence`. Never guess.
2. Every `yes` needs a short quote copied word for word from the evidence, plus its URL.
3. If you cannot quote it, the answer is `no_evidence`.
4. Code checks every quote. A quote that is not found is dropped.
5. Write one plain sentence summarizing the practice. No hype words.
