---
title: 'ZebraFET: a desktop application for scoring, analysing and reporting the zebrafish embryo acute toxicity test (OECD TG 236)'
tags:
  - Python
  - ecotoxicology
  - Danio rerio
  - OECD TG 236
  - dose-response analysis
  - LC50
authors:
  - name: Henrique Tamanini S. Moschen
    orcid: 0000-0002-1920-8915
    corresponding: true
    affiliation: "1, 2"
  - name: Jeanini Zimerman
    orcid: 0009-0007-4063-5456
    affiliation: "3, 4"
  - name: Vinícius de Faria Matos
    orcid: 0009-0007-6971-8909
    affiliation: 4
  - name: Clara Helena Cubas Liberal
    orcid: 0009-0005-5806-9849
    affiliation: 4
  - name: Paula Maria Quaglio Bellozi
    orcid: 0000-0001-6976-9633
    affiliation: "3, 4"
  - name: Andreza Fabro de Bem
    orcid: 0000-0003-1090-5244
    equal-contrib: true
    affiliation: "4, 5"
  - name: Jair Trapé Goulart
    orcid: 0000-0003-0737-1077
    corresponding: true
    equal-contrib: true
    affiliation: "4, 6"
header-includes: |
  \renewcommand{\mathparagraph}{\dagger}
message:
  equal-contrib: These authors jointly supervised this work.
affiliations:
  - name: Toxinology Laboratory, Center for Molecular Biotechnology, University of Brasília, Brasília, DF, Brazil
    index: 1
  - name: Brazilian National Institute of Science and Technology in Sustainable Marine Engineering and Bioeconomy, Rio de Janeiro, RJ, Brazil
    index: 2
  - name: Laboratory of Molecular Pharmacology, Department of Pharmacy, Faculty of Health Sciences, University of Brasília, Brasília, DF, Brazil
    index: 3
  - name: Laboratory of Bioenergetics and Metabolism, Department of Genetics and Morphology, Institute of Biology, University of Brasília, Brasília, DF, Brazil
    index: 4
  - name: Brazilian National Institute of Science and Technology on Neuroimmunomodulation, Oswaldo Cruz Foundation, Rio de Janeiro, RJ, Brazil
    index: 5
  - name: Laboratory of Neuropharmacology, Department of Physiological Sciences, University of Brasília, Brasília, DF, Brazil
    index: 6
date: 11 December 2026
bibliography: paper.bib
---

# Summary

Chemicals are screened for toxicity to fish by exposing zebrafish (*Danio rerio*) embryos to a range of concentrations and recording, at 24-hour intervals, which embryos have died and which show malformations. The procedure is standardised as OECD Test Guideline 236 (TG 236) [@oecd2025tg236], the Fish Embryo Acute Toxicity (FET) test, and its results feed hazard assessment for chemicals and the replacement of tests on juvenile and adult fish. A single study produces several hundred embryo records, often written on paper sheets or typed into spreadsheets and then analysed with separate statistical software.

ZebraFET (version 2.3.1) is a free desktop application for Windows, macOS and Linux that carries one TG 236 study from the experimental design to the report. It plans the concentration series, lays out the multi-well plates, records daily observations with the guideline's vocabulary, keeps the photographs with the wells they show, fits the dose-response curve, derives the median lethal concentration (LC~50~) and the no- and lowest-observed-effect concentrations (NOEC and LOEC), screens the guideline's validity criteria, and exports a Word report and spreadsheet tables. The statistics sit in a Python module that has no dependence on the interface and can be used on its own.

# Statement of need

The FET test is performed in toxicology, pharmacology and ecotoxicology laboratories. A study with five concentrations and three control groups yields about 160–200 embryo records per day, each with a status, up to four lethal and nine sublethal endpoints, and photographs. Transcription errors, inconsistent endpoint names between observers, and the absence of a record separating what was observed from what was assumed can all affect the final LC~50~ and NOEC. Statistical analysis then requires curve fitting and multiplicity-corrected testing, and TG 236 expects a structured report that is assembled by hand.

ZebraFET targets the bench scientist who runs the test and the reviewer who audits it. It records the TG 236 endpoints at data entry, screens the validity criteria, and applies one documented statistical procedure in open code.

# State of the field

Dose-response statistics are well served. The R packages drc [@ritz2015] and bmd [@jensen2020] cover curve fitting and benchmark-dose estimation, MOSAIC [@charles2018] offers comparable procedures through a web interface, the US EPA distributes trimmed Spearman–Kärber and probit programs, and the commercial packages CETIS and ToxRat serve regulatory laboratories. INTOB [@michaelis2025] compares zebrafish embryo observations across studies once they exist. To our knowledge, none of them records daily well-by-well FET observations. Electronic laboratory notebooks and laboratory information systems capture structured data in general, and a laboratory using one has to set up the TG 236 endpoint vocabulary and validity criteria itself.

We did not add data capture to drc or bmd because they are libraries for R sessions, whereas scoring is a graphical workflow that runs over several days and keeps photographs.

# Software design

ZebraFET is written in Python (3.10 or later) using PySide6 [@pyside6], SQLite 3 [@sqlite], NumPy [@harris2020], SciPy [@virtanen2020], pandas [@mckinney2010], Matplotlib [@hunter2007], python-docx [@pythondocx], openpyxl [@openpyxl], Markdown [@pythonmarkdown] and Pillow [@pillow], and has four layers: presentation, business logic, persistence and export (\autoref{fig:architecture}). The interface follows the order of a study, from the projects hub (\autoref{fig:setup}a) through the concentration plan (\autoref{fig:setup}b), plate layout (\autoref{fig:setup}c), daily scoring (\autoref{fig:analysis}a) and photographs (\autoref{fig:analysis}b) to the analysis (\autoref{fig:analysis}c). The statistics module (`biostatistics`) imports no interface, database or Qt code and can be called from a script or notebook, which is also how its tests exercise it. Short tasks run on a thread pool and long operations such as analysis and report generation run on cancellable worker threads.

![Architecture of ZebraFET. Arrows point from a layer to a layer it imports. The constants module is shared by the presentation, business logic and export layers.\label{fig:architecture}](figure1_architecture.png)

Three persistence choices shape the design. Each project is one SQLite database, so a study is self-contained and moves between computers as a single `.zfet` archive. A shared multi-project database would ease cross-study queries that the guideline workflow does not need. The database runs in write-ahead logging mode, so the interface can read while a write is in progress. One connection per project is shared across threads, with writes serialised by a retry-wrapped helper. The schema (version 14) migrates forward, a copy of the database is made before the first pending migration, and a project saved by a newer version is refused.

![Setting up a study in ZebraFET with the reanalysed dataset [@santos2026]. (a) Projects hub. (b) Concentration plan with the serial-dilution calculator. (c) Plate layout.\label{fig:setup}](figure2_setup.png){ width=78% }

The data model separates what an operator entered from what the software inferred. Days are finalised in order. Finalisation checks consistency and writes every unscored well as a carried-forward row flagged as auto-filled; death is irreversible and carries forward, and sublethal findings carry forward only in projects that enable it. A hand edit turns a derived row into an entered one, and reopening a day keeps later rows, which then follow the edit. Consistency flags are recomputed after every saved edit. The generated report states absent controls and blank fields as such.

![Scoring and analysis of the same study. (a) Experiment view with day 4 reopened, showing the status and sublethal findings of one well. (b) Photo documentation, listing the groups suggested for imaging; the three embryo photographs are from a separate experiment and are shown for illustration. (c) Results and analysis for day 4, with the summary table, the fitted curve and the endpoints.\label{fig:analysis}](figure3_analysis.png){ width=80% }

The analysis fits four logistic models (two-parameter with both asymptotes fixed, two three-parameter forms, and the four-parameter model) by weighted non-linear least squares, with groups weighted by the inverse binomial variance, and selects among them by the corrected Akaike criterion [@burnham2002] or by the operator's choice. The LC~50~ is the concentration producing 50% absolute mortality and is reported as not reached when the curve does not cross it. Confidence intervals come from a 500-iteration binomial bootstrap with a fixed seed, with the number of converged resamples reported, and a trimmed Spearman–Kärber estimate [@hamilton1977] accompanies the fitted value. NOEC and LOEC use one-sided Fisher's exact tests against a selectable reference control, adjusted by Holm–Bonferroni [@holm1979], with a Cochran–Armitage trend test [@cochran1954; @armitage1955]. Sublethal endpoints carry Wilson intervals [@wilson1927], odds ratios, Benjamini–Hochberg control of the false discovery rate [@benjamini1995] and a teratogenic index [@selderslaghs2009].

# Research impact statement

*Validation against independent implementations.* We reanalysed the published 96 h exposure of zebrafish embryos to uncoated gadolinium-doped cerium oxide nanoparticles [@santos2026], with 60 embryos at each of six concentrations and in a negative control, and entered the recorded observations in ZebraFET. The published analysis in GraphPad Prism gave an LC~50~ of 65.57 mg/L, a Hill slope of 4.792 and a NOEC of 39.8 mg/L. Fitted without weights to the six group percentages, ZebraFET returns an LC~50~ of 65.57 mg/L and a slope of 4.792, with the two-parameter model selected by corrected Akaike criterion. Under its default binomial weighting the LC~50~ is 65.52 mg/L (0.08% lower) and the slope 4.770 (0.5% lower); the NOEC is 39.8 mg/L, as published, and the LOEC 100.0 mg/L (Holm-adjusted $p$ < 10^-25^). The default binomial bootstrap gives a 95% interval of 56.92–74.98 mg/L (498 of 500 resamples converged), wider than the published 60.46–71.48 mg/L, and the two are computed by different methods. The study is distributed with the code as a project that ZebraFET can import (`examples/CeO2-Gd.zfet`), and `docs/statistics.md` reproduces these endpoints from Python.

We also compared the fitted LC~50~ with drc 3.0.1 on two datasets with a free upper asymptote. The estimates agreed to 0.16% and 0.83%; drc maximises the binomial likelihood, whereas ZebraFET uses binomially weighted least squares. The drc reference values and the script that produced them are committed in the test suite (`tests/test_external_validation.py`).

*Use and release practice.* ZebraFET is used in the Laboratory of Bioenergetics and Metabolism at the University of Brasília and in partner laboratories to record and analyse TG 236 experiments in ongoing studies, mainly of pesticides, new nanomaterials and peptides of medical interest. A study that used it was presented at the 18th Congress of the Brazilian Society of Toxinology. As of December 2026, the installers have been downloaded 52 times across releases, and the Zenodo source archive has been viewed 170 times and downloaded 72 times from outside the authors' laboratory, suggesting early interest. The repository has been public since May 2026, carries eight releases with installers for Windows, macOS and Linux, a Zenodo archive (DOI 10.5281/zenodo.20183712), a Brazilian software registration (INPI BR512026001141-8) and a suite of more than 900 automated tests that runs in continuous integration on Linux before the installers are built.

*Scope of the evidence.* Use beyond the authors' laboratories and their partners has not yet been documented, and the validation uses one published dataset and two small count datasets in the test suite.

# AI usage disclosure

During the preparation of this manuscript, the authors used Claude Sonnet 5 (Anthropic) for English language editing and textual corrections to improve readability, as well as occasional debugging. After using this tool, the authors reviewed and edited the text as needed and take full responsibility for the final content of the publication.

# CRediT authorship contribution statement

Henrique Tamanini S. Moschen: Conceptualization; Data curation; Formal analysis; Investigation; Methodology; Software; Validation; Visualization; Writing – original draft; Writing – review & editing. Jeanini Zimerman: Conceptualization; Investigation; Validation; Writing – review & editing. Vinícius de Faria Matos: Investigation; Validation; Writing – review & editing. Clara Helena Cubas Liberal: Investigation; Validation; Writing – review & editing. Paula Maria Quaglio Bellozi: Validation; Writing – review & editing. Andreza Fabro de Bem: Conceptualization; Supervision; Writing – review & editing. Jair Trapé Goulart: Conceptualization; Supervision; Validation; Writing – review & editing.

# Acknowledgements

We thank the team of the Laboratory of Bioenergetics and Metabolism at the University of Brasília for their support, the veterinarians and technicians of the University of Brasília zebrafish facility, and Diego Sousa-Moura for the zebrafish embryo toxicity dataset reanalysed above. This work was supported by the Coordenação de Aperfeiçoamento de Pessoal de Nível Superior (CAPES, Finance Code 001), the Conselho Nacional de Desenvolvimento Científico e Tecnológico (CNPq, 404466/2023-0 and 201648/2024-5) and the Instituto Nacional de Ciência e Tecnologia de Neuroimunomodulação (INCT-NIM, 485489/2014-1). The funders had no role in the design of the software or the preparation of this paper. The authors declare no competing interests. No animal experiments were performed for this work; the reanalysed observations come from a published study [@santos2026], in which exposure ended at 96 hours post-fertilisation, before independent feeding.

# References
