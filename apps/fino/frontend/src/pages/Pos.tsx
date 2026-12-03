/** نقطة البيع: بحث الأصناف، السلة، العميل، أوساط دفع متعددة، طباعة الفاتورة، تقرير Z. */
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { accountsApi, partnersApi, posApi } from "../api/endpoints";
import type { Invoice, Partner, PosProduct } from "../types";
import { Button, ErrorState, Input, Loading, Modal, Select, Table, useToast } from "../components/ui";
import { formatDate, formatLabel, formatMoney, formatNumber, todayLocalISO } from "../utils/format";
import { printInvoice } from "../utils/print";
import { useAuth } from "../auth/AuthContext";
import { hasCapability } from "../utils/permissions";

interface CartItem {
  product: PosProduct;
  quantity: number;
  unitPrice: number;
}

interface TenderRow {
  accountId: string;
  method: string;
  amount: string;
}

const PAYMENT_METHODS = ["cash", "card", "bank", "transfer", "check"] as const;

function today(): string {
  return todayLocalISO();
}

export default function Pos() {
  const { user } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const canSell = hasCapability(user?.role, "pos");

  const [search, setSearch] = useState("");
  const [cart, setCart] = useState<CartItem[]>([]);
  const [partnerId, setPartnerId] = useState("");
  const [tenders, setTenders] = useState<TenderRow[]>([]);
  const [zOpen, setZOpen] = useState(false);
  const [lastInvoice, setLastInvoice] = useState<Invoice | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const products = useQuery({
    queryKey: ["pos-products", search],
    queryFn: () => posApi.products(search || undefined),
    enabled: canSell,
  });
  const customers = useQuery({
    queryKey: ["pos-customers"],
    queryFn: () => partnersApi.list({ partner_type: "customer", is_active: true }),
    enabled: canSell,
  });
  const accounts = useQuery({
    queryKey: ["pos-accounts"],
    queryFn: () => accountsApi.list({ is_active: true }),
    enabled: canSell,
  });
  const zReport = useQuery({
    queryKey: ["pos-z-report"],
    queryFn: () => posApi.zReport(),
    enabled: zOpen,
  });

  const postableAccounts = useMemo(
    () => (accounts.data ?? []).filter((account) => account.is_postable),
    [accounts.data],
  );

  // الخادم يشترط تساوي وسائل الدفع مع إجمالي الفاتورة — نفس معادلة recalculate_totals
  const total = useMemo(
    () => cart.reduce((sum, item) => sum + item.quantity * item.unitPrice, 0),
    [cart],
  );
  const tenderTotal = useMemo(
    () => tenders.reduce((sum, row) => sum + (Number(row.amount) || 0), 0),
    [tenders],
  );

  const addToCart = (product: PosProduct) => {
    setCart((current) => {
      const existing = current.find((item) => item.product.id === product.id);
      if (existing) {
        return current.map((item) =>
          item.product.id === product.id ? { ...item, quantity: item.quantity + 1 } : item,
        );
      }
      return [...current, { product, quantity: 1, unitPrice: Number(product.sale_price) }];
    });
  };

  const changeQty = (productId: number, delta: number) => {
    setCart((current) =>
      current
        .map((item) =>
          item.product.id === productId
            ? { ...item, quantity: Math.max(0, Number((item.quantity + delta).toFixed(4))) }
            : item,
        )
        .filter((item) => item.quantity > 0),
    );
  };

  const setPrice = (productId: number, price: string) => {
    setCart((current) =>
      current.map((item) =>
        item.product.id === productId ? { ...item, unitPrice: Number(price) || 0 } : item,
      ),
    );
  };

  const saleMutation = useMutation({
    mutationFn: () =>
      posApi.createSale({
        invoice_date: today(),
        partner_id: partnerId ? Number(partnerId) : null,
        lines: cart.map((item) => ({
          product_id: item.product.id,
          quantity: item.quantity,
          unit_price: item.unitPrice,
        })),
        tenders: tenders
          .filter((row) => row.accountId && Number(row.amount) > 0)
          .map((row) => ({
            account_id: Number(row.accountId),
            method: row.method as (typeof PAYMENT_METHODS)[number],
            amount: Number(row.amount),
          })),
      }),
    onSuccess: (invoice) => {
      toast.success(`تم البيع بنجاح — فاتورة ${invoice.number}`);
      setLastInvoice(invoice);
      setCart([]);
      setTenders([]);
      setPartnerId("");
      setSubmitError(null);
      void queryClient.invalidateQueries({ queryKey: ["pos-products"] });
      void queryClient.invalidateQueries({ queryKey: ["pos-z-report"] });
    },
    onError: (error: Error) => setSubmitError(error.message),
  });

  if (!canSell) {
    return (
      <div>
        <div className="page-title"><h2>🛒 نقطة البيع</h2></div>
        <ErrorState message="حسابك الحالي لا يملك صلاحية استخدام نقطة البيع" />
      </div>
    );
  }

  if (products.isLoading || accounts.isLoading || customers.isLoading) return <Loading />;
  if (products.isError) return <ErrorState message={products.error.message} onRetry={() => void products.refetch()} />;

  return (
    <div>
      <div className="page-title">
        <h2>🛒 نقطة البيع</h2>
        <Button variant="secondary" onClick={() => setZOpen(true)}>
          تقرير اليوم (Z-Report)
        </Button>
      </div>

      <div className="pos-grid">
        <div className="card">
          <h3>الأصناف</h3>
          <div className="toolbar">
            <Input
              placeholder="ابحث بالاسم أو الرمز…"
              value={search}
              onChange={setSearch}
            />
          </div>
          {products.data && products.data.length > 0 ? (
            <div className="pos-products">
              {products.data.map((product) => (
                <button
                  type="button"
                  key={product.id}
                  className="pos-product"
                  onClick={() => addToCart(product)}
                  disabled={product.is_service === false && Number(product.quantity) <= 0}
                >
                  <div className="p-name">{product.name}</div>
                  <div className="p-meta">
                    {product.sku} · {formatMoney(product.sale_price)}
                    {product.is_service ? " (خدمة)" : ` · متاح: ${formatNumber(product.quantity)}`}
                  </div>
                </button>
              ))}
            </div>
          ) : (
            <p style={{ color: "var(--muted)" }}>لا توجد أصناف مطابقة للبحث</p>
          )}
        </div>

        <div className="card">
          <h3>السلة</h3>
          {cart.length === 0 ? (
            <p style={{ color: "var(--muted)" }}>اختر الأصناف لإضافتها إلى السلة</p>
          ) : (
            cart.map((item) => (
              <div className="cart-line" key={item.product.id}>
                <span className="grow">{item.product.name}</span>
                <div className="cart-qty">
                  <button type="button" onClick={() => changeQty(item.product.id, -1)}>−</button>
                  <span>{formatNumber(item.quantity)}</span>
                  <button type="button" onClick={() => changeQty(item.product.id, 1)}>+</button>
                </div>
                <input
                  className="input"
                  style={{ width: 100, padding: "4px 6px" }}
                  type="number"
                  step="0.01"
                  min="0"
                  value={item.unitPrice}
                  onChange={(event) => setPrice(item.product.id, event.target.value)}
                  aria-label={`سعر ${item.product.name}`}
                />
                <span style={{ minWidth: 80, textAlign: "left" }}>
                  {formatMoney(item.quantity * item.unitPrice)}
                </span>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => setCart((current) => current.filter((line) => line.product.id !== item.product.id))}
                >
                  حذف
                </button>
              </div>
            ))
          )}

          <div style={{ marginTop: 14 }}>
            <Select
              label="العميل (اتركه فارغًا للبيع النقدي)"
              placeholder="عميل نقدي"
              value={partnerId}
              onChange={setPartnerId}
              options={(customers.data ?? []).map((partner: Partner) => ({
                value: String(partner.id),
                label: `${partner.name} (${partner.code})`,
              }))}
            />

            <div className="field-label" style={{ marginTop: 10 }}>أوساط الدفع</div>
            {tenders.map((row, index) => (
              <div className="tender-row" key={index}>
                <Select
                  value={row.accountId}
                  onChange={(value) =>
                    setTenders((current) => current.map((item, i) => (i === index ? { ...item, accountId: value } : item)))
                  }
                  options={postableAccounts.map((account) => ({
                    value: String(account.id),
                    label: `${account.code} — ${account.name}`,
                  }))}
                  placeholder="الحساب…"
                />
                <Select
                  value={row.method}
                  onChange={(value) =>
                    setTenders((current) => current.map((item, i) => (i === index ? { ...item, method: value } : item)))
                  }
                  options={PAYMENT_METHODS.map((method) => ({ value: method, label: formatLabel(method) }))}
                />
                <Input
                  type="number"
                  step="0.01"
                  min="0"
                  value={row.amount}
                  onChange={(value) =>
                    setTenders((current) => current.map((item, i) => (i === index ? { ...item, amount: value } : item)))
                  }
                />
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => setTenders((current) => current.filter((_, i) => i !== index))}
                >
                  حذف
                </button>
              </div>
            ))}
            <Button
              variant="secondary"
              onClick={() => setTenders((current) => [...current, { accountId: "", method: "cash", amount: "" }])}
            >
              + إضافة وسط دفع
            </Button>
            {tenders.length > 0 && Math.abs(Number(tenderTotal) - Number(total)) > 0.005 && (
              <p className="inline-error">
                مجموع المدفوع ({formatMoney(tenderTotal)}) لا يساوي إجمالي الفاتورة ({formatMoney(total)})
              </p>
            )}
          </div>

          <div className="cart-total">
            <span>الإجمالي</span>
            <span>{formatMoney(total)}</span>
          </div>
          {submitError && <p className="inline-error" role="alert">{submitError}</p>}
          <div className="form-actions">
            <Button
              onClick={() => saleMutation.mutate()}
              loading={saleMutation.isPending}
              disabled={cart.length === 0 || (tenders.length > 0 && Math.abs(Number(tenderTotal) - Number(total)) > 0.005)}
            >
              إتمام البيع وطباعة الفاتورة
            </Button>
            {lastInvoice && (
              <Button variant="secondary" onClick={() => printInvoice(lastInvoice)}>
                إعادة طباعة آخر فاتورة
              </Button>
            )}
          </div>
        </div>
      </div>

      <Modal open={zOpen} title={`تقرير اليوم — ${formatDate(zReport.data?.date ?? today())}`} onClose={() => setZOpen(false)}>
        {zReport.isLoading && <Loading />}
        {zReport.isError && <ErrorState message={zReport.error.message} onRetry={() => void zReport.refetch()} />}
        {zReport.data && (
          <Table
            rows={Object.entries(zReport.data.by_method).map(([method, amount]) => ({ method, amount }))}
            rowKey={(row) => row.method}
            columns={[
              { key: "method", header: "وسيلة الدفع", render: (row) => formatLabel(row.method) },
              { key: "amount", header: "المبلغ", render: (row) => formatMoney(row.amount) },
            ]}
          />
        )}
        {zReport.data && (
          <div style={{ marginTop: 14, lineHeight: 2 }}>
            <div>عدد الفواتير المُرحَّلة: <strong>{formatNumber(zReport.data.invoice_count)}</strong></div>
            <div>إجمالي المبيعات: <strong>{formatMoney(zReport.data.total_sales)}</strong></div>
            <div>إجمالي التحصيل: <strong>{formatMoney(zReport.data.total_collected)}</strong></div>
            <div>الربح الإجمالي: <strong>{formatMoney(zReport.data.gross_profit)}</strong></div>
          </div>
        )}
      </Modal>
    </div>
  );
}
