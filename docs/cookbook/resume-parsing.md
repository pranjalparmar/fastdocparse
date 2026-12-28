# Cookbook: Resume Parsing

An end-to-end worked example: a resume schema, a sample resume, one real `fastdocparse extract` run, and what grounding flagged on it.

Everything on this page lives next to it in [`docs/cookbook/`](.):

| File | What it is |
|---|---|
| [`resume.json`](resume.json) | The schema used below |
| [`sample_resume.pdf`](sample_resume.pdf) | A one-page **synthetic** resume, generated with ChatGPT for this example. Every name, employer, and contact detail in it is fictional. |
| [`sample_resume_output.json`](sample_resume_output.json) | The unedited output of the run below |

## 1. The schema

Contact details are plain text fields. Work experience and education are `list` fields with `sub_fields`, so each job or degree comes back as one dict with the same keys. Skills is a `list` with no `sub_fields`, so it comes back as a list of strings.

```json
{
  "name": "Resume",
  "fields": [
    { "name": "full_name", "description": "The candidate's full name, usually the largest text at the top of the page.", "required": true },
    { "name": "email", "description": "The candidate's email address.", "required": true, "pattern": "[^@\\s]+@[^@\\s]+\\.[A-Za-z]{2,}" },
    { "name": "phone", "description": "The candidate's phone number, copied exactly as printed." },
    { "name": "location", "description": "The candidate's city and state/country, as printed in the header." },
    { "name": "linkedin_url", "description": "The candidate's LinkedIn profile URL, if one is listed." },
    {
      "name": "work_experience",
      "description": "Every job or position held, most recent first.",
      "type": "list",
      "sub_fields": [
        { "name": "company", "description": "Employer name" },
        { "name": "job_title", "description": "Job title or role" },
        { "name": "start_date", "description": "Start date, copied exactly as written on the resume (do not reformat)" },
        { "name": "end_date", "description": "End date, copied exactly as written on the resume (e.g. 'Present'; do not reformat)" },
        { "name": "location", "description": "City/state or 'Remote' for this job, if listed" }
      ]
    },
    {
      "name": "education",
      "description": "Every degree, diploma, or certificate program listed under education.",
      "type": "list",
      "sub_fields": [
        { "name": "institution", "description": "School or university name" },
        { "name": "degree", "description": "Degree name, e.g. 'B.S.' or 'Master of Science'" },
        { "name": "field_of_study", "description": "Major or field of study" },
        { "name": "graduation_date", "description": "Graduation date or year, copied exactly as written" }
      ]
    },
    { "name": "skills", "description": "Every individual skill, tool, or technology listed in the skills section, one entry per skill.", "type": "list" }
  ]
}
```

`full_name` and `email` are `required`: a resume you can't attach to a person or contact is the one case worth failing loudly on. Everything else is optional, because plenty of real resumes leave out a LinkedIn URL or a city.

Check the schema without an LLM call:

```bash
fastdocparse validate-schema docs/cookbook/resume.json
# Schema 'Resume' is valid: 8 fields.
```

## 2. The sample resume

[`sample_resume.pdf`](sample_resume.pdf) is a digital PDF (it has a text layer, so no OCR runs). Two things about it matter for this example:

- **The header has no email address**, only a phone number, a LinkedIn URL, and a city.
- **The two jobs use different date styles**: `Jan 2024 - Dec 2026` and `2022–23`.

## 3. Run it

```bash
fastdocparse extract docs/cookbook/sample_resume.pdf docs/cookbook/resume.json \
  --model gpt-4o-mini --output result.json
```

This is the actual output, unedited, from `gpt-4o-mini` on fastdocparse commit `3388d0d` (December 2026). Three back-to-back runs gave identical results (fastdocparse calls the model at temperature 0), but a different model or model version can answer differently. The `–` in it is the JSON escape for the en dash in `2022–23`.

```json
{
  "_meta": {
    "truncated": false,
    "truncation_reason": null
  },
  "full_name": {
    "value": "ALEX EXAMPLEPERSON",
    "confidence": "high",
    "flags": [
      "grounded"
    ]
  },
  "email": {
    "value": null,
    "confidence": "low",
    "flags": [
      "missing_required"
    ]
  },
  "phone": {
    "value": "(734) 555-0101",
    "confidence": "high",
    "flags": [
      "grounded"
    ]
  },
  "location": {
    "value": "Ann Arbor, MI",
    "confidence": "high",
    "flags": [
      "grounded"
    ]
  },
  "linkedin_url": {
    "value": "linkedin.com/in/alex-exampleperson-example",
    "confidence": "high",
    "flags": [
      "grounded"
    ]
  },
  "work_experience": {
    "value": [
      {
        "company": "ExampleTech Placeholder Inc. (fictional)",
        "job_title": "Software Engineer II",
        "start_date": "Jan 2024",
        "end_date": "Dec 2026",
        "location": "Remote"
      },
      {
        "company": "Fictional Software Company LLC (fictional)",
        "job_title": "Software Engineer I",
        "start_date": "2022\u201323",
        "end_date": null,
        "location": "Remote"
      }
    ],
    "confidence": "high",
    "flags": [
      "grounded"
    ]
  },
  "education": {
    "value": [
      {
        "institution": "Example University (fictional)",
        "degree": "Bachelor of Science",
        "field_of_study": "Computer Science",
        "graduation_date": "2021"
      }
    ],
    "confidence": "high",
    "flags": [
      "grounded"
    ]
  },
  "skills": {
    "value": [
      "Python",
      "Java",
      "TypeScript",
      "JavaScript",
      "SQL",
      "FastAPI",
      "Spring Boot",
      "React",
      "Node.js",
      "AWS",
      "Docker",
      "Kubernetes",
      "Terraform",
      "GitHub Actions",
      "PostgreSQL",
      "Redis",
      "pytest",
      "JUnit",
      "integration testing"
    ],
    "confidence": "high",
    "flags": [
      "grounded"
    ]
  }
}
```

## 4. What grounding caught

**`email` is flagged `missing_required`.** The resume has no email address, so the model correctly returned `null` instead of making one up. Because the schema marks `email` as `required`, that `null` is surfaced as a flag instead of passing silently. 

Every other value is flagged `grounded`: each one appears in the resume's text. That includes values the model had to pick out of a layout, such as `location` (`Ann Arbor, MI` from the header line, not the `Remote` that appears next to each job) and each individual skill from lines like `Languages: Python, Java, TypeScript, JavaScript, SQL`.

**What `grounded` doesn't tell you.** Look at the second job: the model put the whole range `2022–23` into `start_date` and left `end_date` as `null`. Grounding checks that a value appears in the document, not that it landed in the right field, so `"2022–23"` is grounded because it's on the page. Had the model instead expanded the range into `"2022"` and `"2023"`, `"2023"` would have been flagged `ungrounded`, because that string never appears on the resume. 

## 5. Resume-specific notes

**Each job is the same mini-form.** `work_experience` is a `list` with `sub_fields`, so every job comes back with the same keys (company, title, dates, location), whether the resume lists two jobs or ten. Your code can loop over them without special cases.

**Have the model copy dates exactly as written.** Resumes mix styles like `Jan 2024`, `03/2019`, `2022–23`, and `Present`. If the model rewrites `Jan 2024` as `2024-01`, that string isn't in the document, so grounding flags the whole `work_experience` list as `ungrounded` even though the date is right. That's why the date descriptions in this schema say "copied exactly as written (do not reformat)". Convert dates to a standard format in your own code after extraction.
