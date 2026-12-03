# FINO — المراجع البحثية المحاسبية والتنظيمية

> **تحديث 2026-11-23:** قرّر المالك إزالة الضرائب والفاتورة الإلكترونية من نطاق FINO. المراجع الضريبية أدناه أرشيف بحثي تاريخي فقط؛ لا تعتمد عليها للتطبيق الحالي.

**المصدر:** نتائج SIRA في قاعدة المعرفة المشتركة (`sira_findings`, domain=`fino`) — 13 استنتاجًا بالمعرّفات النشطة 511–523 (النسخة 498–510 متجاوزة بأثر `superseded_by`، ولم يُحذف أي سجل).
**تاريخ التحقق:** 2026-11-20 (آخر تحديث للمعرّفات: 2026-11-20) · **المنهجية:** مصدر أساسي رسمي لكل استنتاج + تحقق من النص الأصلي؛ درجة الثقة `provisional` تعني: مصدر أولي موثق واحد ولم يُتحقق منه بمصدر مستقل بعد.
**مهم:** هذه المراجع مرجعية تصميمية فقط، وليست رأيًا ضريبيًا أو محاسبيًا معتمدًا. أي التزام ضريبي أو محاسبي في مصر يحتاج **محاسبًا مرخصًا**.

## ملخص التغطية في الكود

| # | الموضوع | أين انعكس في FINO | الحالة |
|---|---|---|---|
| 1 | `egypt_vat_general_rate` | seed (ضريبة VAT14) و`app/services/invoicing.py` (حساب الضريبة على الصافي) — القيمة الافتراضية نقطة انطلاق فقط وتحتاج اعتماد محاسب. | provisional |
| 2 | `egypt_vat_medical_devices_rate` | جدول الضرائب في `app/db/seed.py` — لا تُضاف تلقائيًا؛ تُضاف يدويًا للأصناف المؤهلة بعد التحقق. | provisional |
| 3 | `egypt_einvoice_mandate_decisions` | خارج نطاق النسخة الحالية — لا يوجد في FINO أي تكامل مع منظومة الفاتورة الإلكترونية. | provisional |
| 4 | `egypt_einvoice_integration_endpoints` | خارج نطاق النسخة الحالية (لا تكامل EGS في الكود اليوم). | provisional |
| 5 | `egypt_einvoice_signature_methods` | خارج نطاق النسخة الحالية. | provisional |
| 6 | `egypt_einvoice_item_coding_egs` | خارج نطاق النسخة الحالية — ترميز EGS غير مطبق على الأصناف. | provisional |
| 7 | `egypt_einvoice_document_rules` | خارج نطاق النسخة الحالية — لا يُولَّد UUID ولا رقم موحد في FINO اليوم. | provisional |
| 8 | `egypt_einvoice_api_query_limit` | غير منطبق — لا استعلام لواجهات الفاتورة الإلكترونية في الكود. | provisional |
| 9 | `ifrs_ias2_inventory_costing` | `app/services/inventory.py` (المتوسط المرجح) و`app/services/invoicing.py` (تكلفة البضاعة المباعة). | provisional |
| 10 | `ifrs_15_retail_revenue` | `app/api/routers/pos.py` و`app/api/routers/transactions.py` — الاعتراف بالإيراد عند تسليم البضاعة/التحقق من الأداء. | provisional |
| 11 | `ifrs_ias1_minimum_financial_statements` | `app/services/reports.py` (قائمة الدخل، المركز المالي، ...) — النطاق الأدنى للتقارير. | provisional |
| 12 | `ifrs_9_receivables_impairment` | غير مطبق (مستقبل): FINO لا يحتسب خسائر متوقعة للذمم؛ لا يوجد حاليًا مخصص خسائر متوقعة للذمم المدينة. | provisional |
| 13 | `egypt_statutory_reporting_requirements_open_gap` | فجوة مفتوحة — لا يُعتمد أي تقرير مالي رسمي في FINO قبل مصدر قانوني موثق ومراجعة محاسب. | unreviewed |

## التفاصيل

### 1. egypt_vat_general_rate  (provisional)
**الاستنتاج:** In Egypt, the general VAT rate on goods and services is 14% starting from fiscal year 2017/2018 (it was 13% in fiscal year 2016/2017). The rate is set in Article 3 first paragraph of VAT Law 67/2016, and its latest published wording is in Law 149/2026 which replaced that paragraph together with Article 5 fourth paragraph, Article 28 bis (A) and Article 30 first paragraph third clause.

**الأدلة:**
- Read the numbered text of the official gazette PDF of Law 149/2026, page 1, Article 3 first paragraph, verified by rendering the page as an image and reading it directly.
- The gazette header reads: Official Gazette, issue 30 bis (A), 28 July 2026, page 4.
- Cross-checked that the ETA website lists Law 67/2016 and Law 149/2026 as the current VAT legal texts.

**المصادر:**
- https://eta.gov.eg/sites/default/files/2026-08/law.no_.149.of_.2026.pdf
- https://eta.gov.eg/sites/default/files/2024-03/vat-law_no.67-2016.pdf
- https://www.eta.gov.eg/ar/content/qwanyn-aldrybt-ly-alqymt-almdaft

**الجهات المصدرة:** eta.gov.eg

### 2. egypt_vat_medical_devices_rate  (provisional)
**الاستنتاج:** Egyptian VAT Law 67/2016 Article 3 first paragraph also states a 5% rate on machines, equipment and medical devices used in producing goods or in providing services, excluding furniture and passenger cars, and treats devices used for medical purposes as medical devices for applying this exception.

**الأدلة:**
- Same official gazette page image of Law 149/2026, the sentence following the general rate clause in Article 3 first paragraph.

**المصادر:**
- https://eta.gov.eg/sites/default/files/2026-08/law.no_.149.of_.2026.pdf

**الجهات المصدرة:** eta.gov.eg

### 3. egypt_einvoice_mandate_decisions  (provisional)
**الاستنتاج:** The Egyptian Tax Authority publishes the e-invoicing mandate decisions on its official portal. The published decisions are: decision 386 of 2020 (phase 1, 134 companies), decision 518 of 2020 (phase 2, 347 companies), decision 85 of 2021 (phase 3), decision 195 of 2021 (medium-sized taxpayers and major freelancers), decision 443 of 2021 (phase 5), decision 619 of 2021 (phase 6), decision 208 of 2022 (companies registered in Cairo, Giza and Qalyubia), and decision 323 of 2022 (phase 8). Each decision is published as a PDF on the ETA website.

**الأدلة:**
- Fetched the official ETA page for the mandate decisions and extracted the eight linked decision PDF file names and their URLs.
- The related inquiry page einvoice-inquiry on the same portal lets a taxpayer check his own mandate phase.

**المصادر:**
- https://www.eta.gov.eg/ar/content/qrarat-alalzam-bmnzwmt-alfatwrt-alalktrwnyt
- https://eta.gov.eg/sites/default/files/2021-09/law-85-2021_0.pdf
- https://eta.gov.eg/sites/default/files/2022-03/LAW-208-2022.pdf
- https://eta.gov.eg/sites/default/files/2022-07/law-323-efatora8.pdf
- https://www.eta.gov.eg/ar/einvoice-inquiry

**الجهات المصدرة:** eta.gov.eg

### 4. egypt_einvoice_integration_endpoints  (provisional)
**الاستنتاج:** The official ETA taxpayer readiness guide publishes the e-invoicing integration endpoints: SDK at https://sdk.PREPROD.invoicing.eta.gov.eg/ for pre-production and https://sdk.invoicing.eta.gov.eg/ for production, APIs at https://api.preprod.invoicing.eta.gov.eg/, and the taxpayer portal at https://preprod.invoicing.eta.gov.eg/. Integration means exchanging documents between the ERP and the e-invoicing system through these APIs, and the SDK is used to test the integration.

**الأدلة:**
- Extracted the endpoint table from the text layer of the official second part readiness guide PDF (26 pages), part on integration and the electronic signature.

**المصادر:**
- https://eta.gov.eg/sites/default/files/2023-01/Taxpayers-Readiness-Guide-Second%20Part-2023.pdf
- https://eta.gov.eg/sites/default/files/2023-01/Taxpayers-Introductory-Guide-Arabic_v2-2023.pdf

**الجهات المصدرة:** eta.gov.eg

### 5. egypt_einvoice_signature_methods  (provisional)
**الاستنتاج:** The official ETA guides state that the electronic signature (توقيع إلكتروني) is the official signature of the taxpayer and that the electronic seal (E-Seal) is technically equivalent to a signature. Two routes exist: the electronic signature, and the E-Seal certificate that companies and individuals can obtain directly from the Tax Authority. To obtain the E-Seal certificate the request (contract) must be submitted and signed by the company manager or its legally authorized representative with a bank-verified signature, together with the required documents, and the ERP of the company must be technically adapted to use the certificate.

**الأدلة:**
- Extracted the electronic signature section from the text layer of the official second part readiness guide and the introductory guide including the E-Seal certificate issuance requirements.

**المصادر:**
- https://eta.gov.eg/sites/default/files/2023-01/Taxpayers-Readiness-Guide-Second%20Part-2023.pdf
- https://www.eta.gov.eg/sites/default/files/2023-01/Taxpayers-Introductory-Guide-Arabic_v2-2023.pdf
- https://www.eta.gov.eg/ar/content/altwqy-alalktrwny

**الجهات المصدرة:** eta.gov.eg

### 6. egypt_einvoice_item_coding_egs  (provisional)
**الاستنتاج:** The official ETA integration guide describes the local item coding method EGS: the EGS code is composed of the registration number plus the internal code of the goods or service, and EGS codes of goods and services are linked to the fourth level of the Global Product Classification (GPC). The guide also compares EGS with the GS1 standard, where GS1 uses a 13 digit code.

**الأدلة:**
- Extracted the EGS section and the comparison table with the GS1 standard from the official second part readiness guide.

**المصادر:**
- https://eta.gov.eg/sites/default/files/2023-01/Taxpayers-Readiness-Guide-Second%20Part-2023.pdf

**الجهات المصدرة:** eta.gov.eg

### 7. egypt_einvoice_document_rules  (provisional)
**الاستنتاج:** The official ETA guides describe the issuance flow: the ERP builds the electronic document, sends it to the electronic signature server where it is signed, then submits it to the e-invoicing system, which issues the unified invoice number (UUID) used to retrieve the document. For documents issued to individuals, the national ID number is validated before issuing the document. Self-registration is done through the portal, and registration in phase 1 and later requires uploading the registration documents.

**الأدلة:**
- Extracted the issuance scenario, the unified invoice number and the national ID validation statements from the official introductory guide PDF (46 pages).

**المصادر:**
- https://eta.gov.eg/sites/default/files/2023-01/Taxpayers-Introductory-Guide-Arabic_v2-2023.pdf
- https://www.eta.gov.eg/ar/content/e-invoice-services

**الجهات المصدرة:** eta.gov.eg

### 8. egypt_einvoice_api_query_limit  (provisional)
**الاستنتاج:** The Egyptian Tax Authority portal publishes a technical notice that the Get Recent Documents API query was amended so that a single document query returns at most 100 invoices, and it warns ERP users about this change.

**الأدلة:**
- Read the ERP user notice text on the official ETA e-invoicing services page of the portal.

**المصادر:**
- https://www.eta.gov.eg/ar/content/e-invoice-services

**الجهات المصدرة:** eta.gov.eg

### 9. ifrs_ias2_inventory_costing  (provisional)
**الاستنتاج:** IAS 2 states that the cost of inventories comprises all costs of purchase, costs of conversion including direct labour and production overhead, and other costs incurred in bringing the inventories to their present location and condition. For items that are ordinarily interchangeable, the cost formula is either first-in first-out or weighted average, while specific identification applies to items that are not ordinarily interchangeable. When inventories are sold, their carrying amount is recognised as an expense in the period in which the related revenue is recognised, and inventories are written down to net realisable value. IAS 2 does not itself mandate perpetual inventory keeping, so a choice between perpetual and periodic inventory systems is an accounting policy decision that stays consistent with the standard.

**الأدلة:**
- Read the IFRS Foundation official summary page of IAS 2, which states the cost components, the permitted cost formulas, the recognition of cost on sale and the net realisable value write-down.

**المصادر:**
- https://www.ifrs.org/issued-standards/list-of-standards/ias-2-inventories/

**الجهات المصدرة:** ifrs.org

### 10. ifrs_15_retail_revenue  (provisional)
**الاستنتاج:** IFRS 15 sets out five steps for recognising revenue, and revenue is recognised when a performance obligation is satisfied by transferring the promised good or service to the customer, which happens when the customer obtains control of that good or service. IFRS 15 replaces IAS 11 and IAS 18 and provides a comprehensive framework for revenue from contracts with customers.

**الأدلة:**
- Read the IFRS Foundation official summary page of IFRS 15, including the five steps and the replacement of IAS 11 and IAS 18.

**المصادر:**
- https://www.ifrs.org/issued-standards/list-of-standards/ifrs-15-revenue-from-contracts-with-customers/

**الجهات المصدرة:** ifrs.org

### 11. ifrs_ias1_minimum_financial_statements  (provisional)
**الاستنتاج:** IAS 1 requires a complete set of financial statements including a statement of financial position as at the end of the period, a statement of profit or loss and other comprehensive income for the period, a statement of changes in equity, a statement of cash flows and notes. An entity whose financial statements comply with IFRS Standards must make an explicit and unreserved statement of that compliance in the notes, and must not describe financial statements as complying with IFRS unless they do.

**الأدلة:**
- Read the IFRS Foundation official summary page of IAS 1 including the required statements and the compliance statement requirement.

**المصادر:**
- https://www.ifrs.org/issued-standards/list-of-standards/ias-1-presentation-of-financial-statements/

**الجهات المصدرة:** ifrs.org

### 12. ifrs_9_receivables_impairment  (provisional)
**الاستنتاج:** IFRS 9 requires an entity to recognise a financial asset or liability when it becomes party to the contractual provisions of the instrument, and at initial recognition financial assets are classified on the basis of the business model for managing the asset and the contractual cash flow characteristics, including the business model whose objective is to hold assets in order to collect contractual cash flows and the requirement that those cash flows are solely payments of principal and interest. The standard also introduces the expected credit loss model for impairment.

**الأدلة:**
- Read the IFRS Foundation official summary page of IFRS 9 including recognition, classification by business model and contractual cash flow characteristics, and the expected credit loss model.

**المصادر:**
- https://www.ifrs.org/issued-standards/list-of-standards/ifrs-9-financial-instruments/

**الجهات المصدرة:** ifrs.org

### 13. egypt_statutory_reporting_requirements_open_gap  (unreviewed)
**الاستنتاج:** The Egyptian statutory layer on top of IFRS for a private retail company is still unverified. It must be confirmed from primary sources: the deadline for presenting and approving the annual financial statements under the Companies Law 159 of 1981, the thresholds that make the audit of financial statements mandatory, and whether Egyptian Accounting Standards apply to the entity, plus any filing obligation to GAFI or the Financial Supervisory Authority. SIRA could not read these primary sources from the environment: efsa.gov.eg and manshurat.org were unreachable, gafi.gov.eg returned a page without readable text, and egx.com.eg is behind a web application firewall. This item is an open research gap and must not be treated as confirmed.

**الأدلة:**
- HTTP probe from the runtime environment: efsa.gov.eg and manshurat.org returned connection failure, gafi.gov.eg returned HTTP 200 with no readable body text, egx.com.eg returned a WAF challenge page.

---

## الدفعة الثانية (SIRA) — المعرّفات 524–531

**التاريخ:** 2026-11-20 · **المنهجية:** نفس المنهج (مصدر أولي رسمي + تحليل هندسي مُعلَّم `engineering_analysis`).
**درجة الثقة:** `provisional` = مصدر أولي واحد موثق؛ `engineering_analysis` = تحليل داخلي يحتاج مراجعة محاسب؛ `unreviewed` = غير متأكد ويجب ألا يُستخدم كحقيقة.

| # | المعرّف | الموضوع | الثقة | الأثر على FINO |
|---|---|---|---|---|
| 14 | 524 | `ias7_cash_flow_statement_requirements` | provisional | مرجع تصميمي Outside نطاق النسخة الحالية: لا يوجد في FINO عرض تدفقات نقدية (انظر theses 525). |
| 15 | 525 | `ias7_cash_flow_from_journal_entries_analysis` | engineering_analysis | فجوة تنفيذية معلنة: لا يوجد اليوم حقل تصنيف في `app/models/accounting.py::JournalLine` ولا تقرير تدفقات نقدية. مخطط مقترح موثّق في README (القسم 10) كخطوة تالية. |
| 16 | 526 | `ias2_write_down_net_realisable_value` | provisional | غير مطبق في FINO اليوم: لا يوجد إجراء write-down ولا حساب مخصص. مُدرج كأولوية في خارطة الطريق المحاسبية. |
| 17 | 527 | `ifrs9_expected_credit_loss_model` | provisional | غير مطبق: FINO لا يحتسب مخصص خسائر متوقعة للذمم (مذكور كفجوة). |
| 18 | 528 | `ifrs_for_smes_simplified_impairment` | provisional | مرجع لخارطة الطريق: يمكن اعتماده كنموذج مبسط لاختبار impairment الذمم بعد تأكيد المعيار المنطبق. |
| 19 | 529 | `egypt_ereceipt_regime_and_pos_approval` | provisional | أثر مباشر على成了一个らない: FINO برنامج قائم بذاته ولا يغطي بُعد الجهاز المعتمد؛ الاستخدام التشغيلي الداخلي ممكن، أما إصدار إيصالات رسمية فيحتاج جهازًا معتمدًا + تسجيل لدى مصلحة الضرائب. |
| 20 | 530 | `egypt_pos_device_technical_requirements` | provisional | قيد تشغيلي موثّق في README: FINO لا يُعد جهاز POS معتمدًا، وأي مسار نحو إيصالات رسمية يستوجب امتثالًا على مستوى الجهاز. |
| 21 | 531 | `egypt_income_tax_inventory_costing_open_gap` | unreviewed | قيد قائم: متوسط التكلفة في FINO قاعدة محاسبية تشغيلية، وليست اعتمادًا ضريبيًا — موثّق في README وفي `docs/FINO_RESEARCH_REFERENCES.md`. |

### التفاصيل

#### 524. ias7_cash_flow_statement_requirements (provisional)
- **الاستنتاج:** IOS 7 يوجب بيانًا للتدفقات النقديةuascii موزع على تشغيلية/استثمارية/تمويلية؛ الطريقة المباشرة تكشف صافي المقبوضات والدفوعات الرئيسية، وغير المباشرة تبرح الربح، والمrequirement يفصل النقد المكافئ نقدًا في نهاية الفترة.
- **الأثر على FINO:** مرجع تصميمي Outside نطاق النسخة الحالية: لا يوجد في FINO عرض تدفقات نقدية (انظر theses 525).

#### 525. ias7_cash_flow_from_journal_entries_analysis (engineering_analysis)
- **الاستنتاج:** من قيود FINO الحالية يمكن استخراج التدفقات النقدية فقط إذا يحمل كل سطر نقدية/بنك تصنيفًا (تحصيلات عملاء، سداد موردين، مصروفات مدفوعة، حركات بنكية، قروض، حركات ملكية). لا يمكن استخراج رصيد أول وآخر النقد المكافئ نقدًا ولا فصل الضريبة في المقبوضات الشاملة بدون بيانات إضافية. المبيعات الآجلة والمستحقات والاستهلاك غير النقدي لا تدخل البيان المباشر.
- **الأثر على FINO:** فجوة تنفيذية معلنة: لا يوجد اليوم حقل تصنيف في `app/models/accounting.py::JournalLine` ولا تقرير تدفقات نقدية. مخطط مقترح موثّق في README (القسم 10) كخطوة تالية.

#### 526. ias2_write_down_net_realisable_value (provisional)
- **الاستنتاج:** IAS 2 يفرض قياس المخزون بأقل التكلفة صافية القيمة القابلة للتحقق، والاختبار على مستوى الصنف في نظام المتوسط المرجح، WRITE-DOWN بالفرق، ويُرحَّل مدين مصروف انخفاض القيمة (مع إبقاء تكلفة المخزون ظاهرة في ميزان المراجعة)، ويُسمح بالعكس عند تعافي القيمة القابلة للتحقق. أرقام الفقرات تحتاج تأكيدًا من النص الرسمي.
- **الأثر على FINO:** غير مطبق في FINO اليوم: لا يوجد إجراء write-down ولا حساب مخصص. مُدرج كأولوية في خارطة الطريق المحاسبية.

#### 527. ifrs9_expected_credit_loss_model (provisional)
- **الاستنتاج:** IFRS 9 يقر نموذج الخسائر-credit المتوقعة، وللذمم التجارية النهج المبسط (خسائر عمرية مع تعديل forward-looking). طريقة ثابتة بلا تعديل أو تحميل المصروف على الإيراد بدل مخصص لا تطابق IFRS 9. مراجع الفقرات لم تُقرأ من النص الرسمي في هذه الجلسة وهذا مذكور في الاستنتاج نفسه.
- **الأثر على FINO:** غير مطبق: FINO لا يحتسب مخصص خسائر متوقعة للذمم (مذكور كفجوة).

#### 528. ifrs_for_smes_simplified_impairment (provisional)
- **الاستنتاج:** نص IFRS for SMEs 2025 (الفقرات 11.21 إلى 11.26) يوجب تقييم أدلة موضوعية في نهاية كل فترة، والاعتراف بخسارة impairment في الربح أو الخسارة فورًا، والقياس بعدد خصم من مخصص أو بتخفيض مباشر، ويسمح بالعكس عند التحسّن الموضوعي بحد أقصى هو قيمة ما قبل الـ impairment. هذا معيار مختلف عن IFRS 9 ولا يحل محله، ويصلح كنموذج مبسط لمتجزئة صغيرة مع تأكيد المعيار المنطبق في مصر.
- **الأثر على FINO:** مرجع لخارطة الطريق: يمكن اعتماده كنموذج مبسط لاختبار impairment الذمم بعد تأكيد المعيار المنطبق.

#### 529. egypt_ereceipt_regime_and_pos_approval (provisional)
- **الاستنتاج:** منظومة الإيصالات الإلكترونية منفصلة تمامًا عن الفاتورة الإلكترونية، ولها قرارات خاصة (قرار محافظ臨時 230/2022 المعدل ب38/2024، ثم قرارات المراحل من 289/2022 حتى 361/2025). لإصدار إيصالات على أجهزة POS يجب التقديم لمصلحة الضرائب بطلب اعتماد جهاز POS الرسمي (رقم ضريبي، النشاط، عدد الفروع، إقرار مطابقة نظام 프로그램/الأجهزة، والتزام بإرسال الإيصالات فور استلام الجهاز)، استنادًا إلى القانون 207/2020 و211/2020.
- **الأثر على FINO:** أثر مباشر على成了一个らない: FINO برنامج قائم بذاته ولا يغطي بُعد الجهاز المعتمد؛ الاستخدام التشغيلي الداخلي ممكن، أما إصدار إيصالات رسمية فيحتاج جهازًا معتمدًا + تسجيل لدى مصلحة الضرائب.

#### 530. egypt_pos_device_technical_requirements (provisional)
- **الاستنتاج:** المتطلبات الفنية الرسمية v3.2 تشترط في كاشير نقطة البيع دعم مسح QR إلكتروني وورقي، وأمن PCI PTS 5.x فما فوق، وطابعة 25 ips ب-roll 40mm ودعم عربي، وواجهات USB/LAN/serial. ومصلحة الضرائب تنشر قائمة معتمدي أجهزة POS (إصدار 29، سبتمبر 2026) ونظام مراقبة متعدد الموردين ودليل تسجيل. النتيجة: نظام برمجي على طرفية غير ضمن القائمة المعتمدة لا يستوفي جانب الجهاز في نظام الإيصالات.
- **الأثر على FINO:** قيد تشغيلي موثّق في README: FINO لا يُعد جهاز POS معتمدًا، وأي مسار نحو إيصالات رسمية يستوجب امتثالًا على مستوى الجهاز.

#### 531. egypt_income_tax_inventory_costing_open_gap (unreviewed)
- **الاستنتاج:** قاعدة تكلفة المخزون من منظور ضريبة الدخل لم تتأكد بعد لأن PDF قانون ضريبة الدخل 91/2005 المنشور مسحوب ضوئيًا بلا طبقة نصية (71 صفحة). تحتاج قراءة بصرية للنص الرسمي أو نسخة رسمية قابلة للطباعة ثم تأكيدها مع محاسب معتمد. لا يجوز تثبيت المتوسط المرجح مقابل FIFO ضريبيًا قبل إغلاق هذه الفجوة.
- **الأثر على FINO:** قيد قائم: متوسط التكلفة في FINO قاعدة محاسبية تشغيلية، وليست اعتمادًا ضريبيًا — موثّق في README وفي `docs/FINO_RESEARCH_REFERENCES.md`.
