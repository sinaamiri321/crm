package com.crm.messenger

import android.annotation.SuppressLint
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.view.Gravity
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.ProgressBar
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import ir.cafebazaar.poolakey.Connection
import ir.cafebazaar.poolakey.Payment
import ir.cafebazaar.poolakey.config.PaymentConfiguration
import ir.cafebazaar.poolakey.config.SecurityCheck
import ir.cafebazaar.poolakey.request.PurchaseRequest
import org.json.JSONObject

/**
 * پوستهٔ WebView به‌جای Compose: ابعاد WebView همیشه دقیقاً برابر فضای قابل‌استفادهٔ صفحه است
 * (بدون وابستگی به اندازه‌گیری Compose)، و پرداخت درون‌برنامه‌ای کافه‌بازار با Poolakey از طریق
 * پل جاوااسکریپت `window.Bazaar` در اختیار رابط وب قرار می‌گیرد.
 */
class MainActivity : ComponentActivity() {
    private lateinit var webView: WebView
    private lateinit var progress: ProgressBar
    private var chooserCallback: ValueCallback<Array<Uri>>? = null
    private var payment: Payment? = null
    private var connection: Connection? = null
    private var bazaarReady = false

    private val filePicker = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        chooserCallback?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result.resultCode, result.data))
        chooserCallback = null
    }

    @SuppressLint("SetJavaScriptEnabled", "AddJavascriptInterface")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)

        val root = FrameLayout(this).apply { setBackgroundColor(Color.parseColor("#F2F3F7")) }
        webView = WebView(this).apply {
            layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
            setBackgroundColor(Color.TRANSPARENT)
        }
        progress = ProgressBar(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER
            )
        }
        root.addView(webView)
        root.addView(progress)
        setContentView(root)

        // فاصله از نوار وضعیت/ناوبری/برش صفحه/کیبورد را خود ویو می‌گیرد؛ وب‌ویو دقیقاً در بقیهٔ صفحه قرار می‌گیرد
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val i = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime()
            )
            v.setPadding(i.left, i.top, i.right, i.bottom)
            WindowInsetsCompat.CONSUMED
        }
        WindowCompat.getInsetsController(window, root).isAppearanceLightStatusBars = true

        setupWebView()
        setupBazaar()

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) {
                    webView.goBack()
                } else {
                    isEnabled = false
                    onBackPressedDispatcher.onBackPressed()
                }
            }
        })

        webView.loadUrl(BuildConfig.API_BASE_URL)
    }

    @SuppressLint("SetJavaScriptEnabled", "AddJavascriptInterface")
    private fun setupWebView() {
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = true
        }
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, false)
        webView.addJavascriptInterface(BazaarBridge(), "Bazaar")
        // با هر تغییر اندازهٔ WebView (چرخش، کیبورد، ...) ارتفاع تازه به صفحه داده می‌شود
        webView.addOnLayoutChangeListener { _, l, t, r, b, ol, ot, or2, ob ->
            if ((b - t) != (ob - ot) || (r - l) != (or2 - ol)) applyLayoutFix()
        }

        webView.webViewClient = object : WebViewClient() {
            override fun onPageStarted(view: WebView?, url: String?, favicon: android.graphics.Bitmap?) {
                applyLayoutFix()
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                progress.visibility = android.view.View.GONE
                applyLayoutFix()
            }

            override fun onReceivedError(view: WebView?, request: WebResourceRequest?, error: WebResourceError?) {
                if (request?.isForMainFrame == true) {
                    progress.visibility = android.view.View.GONE
                    val html = "<html dir='rtl'><body style='font-family:sans-serif;text-align:center;padding:48px 24px'>" +
                        "<h3>اتصال به سرور برقرار نیست</h3>" +
                        "<p><a href='${BuildConfig.API_BASE_URL}'>تلاش دوباره</a></p></body></html>"
                    view?.loadDataWithBaseURL(BuildConfig.API_BASE_URL, html, "text/html", "utf-8", null)
                }
            }

            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val uri = request?.url ?: return false
                val ownHost = Uri.parse(BuildConfig.API_BASE_URL).host
                if (uri.scheme == "https" && uri.host != ownHost) {
                    runCatching { startActivity(Intent(Intent.ACTION_VIEW, uri)) }
                    return true
                }
                return false
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                view: WebView?,
                callback: ValueCallback<Array<Uri>>?,
                params: FileChooserParams?
            ): Boolean {
                chooserCallback?.onReceiveValue(null)
                chooserCallback = callback
                val intent = params?.createIntent()
                    ?: Intent(Intent.ACTION_GET_CONTENT).apply {
                        type = "*/*"
                        addCategory(Intent.CATEGORY_OPENABLE)
                    }
                return try {
                    filePicker.launch(intent)
                    true
                } catch (_: Exception) {
                    chooserCallback = null
                    false
                }
            }
        }
    }

    /**
     * سپر ایمنی چیدمان: ارتفاع واقعی WebView را (به پیکسل CSS) به صفحه می‌دهد و CSS اصلاحی تزریق می‌کند؛
     * بنابراین حتی اگر `100vh/100dvh` در WebView گوشی اشتباه محاسبه شود یا سرور هنوز آپدیت نشده باشد،
     * صفحه دقیقاً همان‌قدر که WebView جا دارد کش می‌آید و صفحهٔ ورود از بالا بریده نمی‌شود.
     */
    private fun applyLayoutFix() {
        val h = (webView.height / resources.displayMetrics.density).toInt()
        val js = "(function(){var d=document;if(!d.head)return;" +
            (if (h > 0) "d.documentElement.style.setProperty('--appH','" + h + "px');" else "") +
            "var s=d.getElementById('__fix');if(!s){s=d.createElement('style');s.id='__fix';d.head.appendChild(s)}" +
            "s.textContent='html,body{height:100%!important}:root{padding:0!important}" +
            "#app{position:fixed!important;top:0!important;bottom:0!important;left:0!important;right:0!important;" +
            "height:var(--appH,auto)!important;min-height:0!important;margin:0 auto!important}" +
            ".login{height:100%!important;min-height:0!important;overflow-y:auto!important;justify-content:flex-start!important}" +
            ".login>:first-child{margin-top:auto}.login>:last-child{margin-bottom:auto}';})();"
        webView.evaluateJavascript(js, null)
    }

    // ---------------- کافه‌بازار (Poolakey) ----------------
    private fun setupBazaar() {
        val config = PaymentConfiguration(
            localSecurityCheck = SecurityCheck.Enable(rsaPublicKey = BuildConfig.BAZAAR_RSA_KEY)
        )
        payment = Payment(context = this, config = config)
        connect(null)
    }

    /** به بازار وصل می‌شود؛ بعد از اتصال موفق، [onReady] اجرا می‌شود. */
    private fun connect(onReady: (() -> Unit)?) {
        val p = payment ?: return
        connection?.disconnect()
        bazaarReady = false
        connection = p.connect {
            connectionSucceed {
                bazaarReady = true
                onReady?.invoke()
            }
            connectionFailed { emit("error", "msg" to "اتصال به کافه‌بازار برقرار نشد. بازار نصب و وارد حساب باشد.") }
            disconnected { bazaarReady = false }
        }
    }

    private fun withBazaar(action: () -> Unit) {
        if (bazaarReady) action() else connect(action)
    }

    private fun startPurchase(sku: String, payload: String) = withBazaar {
        payment?.purchaseProduct(
            registry = activityResultRegistry,
            request = PurchaseRequest(
                productId = sku,
                payload = payload,
                dynamicPriceToken = BuildConfig.BAZAAR_DYNAMIC_KEY
            )
        ) {
            purchaseFlowBegan { }
            failedToBeginFlow { emit("error", "msg" to "شروع پرداخت ممکن نشد") }
            purchaseSucceed { purchase ->
                emit(
                    "purchase",
                    "sku" to purchase.productId,
                    "token" to purchase.purchaseToken,
                    "orderId" to purchase.orderId,
                    "originalJson" to purchase.originalJson,
                    "signature" to purchase.dataSignature
                )
            }
            purchaseCanceled { emit("cancel") }
            purchaseFailed { emit("error", "msg" to "پرداخت ناموفق بود") }
        }
    }

    private fun consume(token: String) = withBazaar {
        payment?.consumeProduct(purchaseToken = token) {
            consumeSucceed { }
            consumeFailed { }
        }
    }

    /** خریدهایی که پرداخت شده ولی هنوز مصرف نشده‌اند (مثلاً اپ وسط ثبت روی سرور بسته شده) را دوباره می‌فرستد. */
    private fun restore() = withBazaar {
        payment?.getPurchasedProducts {
            querySucceed { list ->
                list.forEach { purchase ->
                    emit(
                        "purchase",
                        "sku" to purchase.productId,
                        "token" to purchase.purchaseToken,
                        "orderId" to purchase.orderId,
                        "originalJson" to purchase.originalJson,
                        "signature" to purchase.dataSignature
                    )
                }
            }
            queryFailed { }
        }
    }

    private fun emit(type: String, vararg fields: Pair<String, String>) {
        val o = JSONObject().put("type", type)
        fields.forEach { o.put(it.first, it.second) }
        runOnUiThread { webView.evaluateJavascript("window.bzResult&&window.bzResult($o)", null) }
    }

    private inner class BazaarBridge {
        @JavascriptInterface
        fun buy(sku: String, payload: String) {
            runOnUiThread { startPurchase(sku, payload) }
        }

        @JavascriptInterface
        fun consume(token: String) {
            runOnUiThread { this@MainActivity.consume(token) }
        }

        @JavascriptInterface
        fun restore() {
            runOnUiThread { this@MainActivity.restore() }
        }
    }

    override fun onDestroy() {
        connection?.disconnect()
        connection = null
        webView.apply {
            stopLoading()
            loadUrl("about:blank")
            clearHistory()
            removeAllViews()
            destroy()
        }
        super.onDestroy()
    }
}
