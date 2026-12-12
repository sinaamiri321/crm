package com.crm.messenger

import android.annotation.SuppressLint
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.viewinterop.AndroidView

class MainActivity : ComponentActivity() {
    private var webView: WebView? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme {
                var loading by remember { mutableStateOf(true) }
                var chooserCallback by remember { mutableStateOf<ValueCallback<Array<Uri>>?>(null) }
                val filePicker = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
                    val uris = if (result.resultCode == RESULT_OK && result.data != null)
                        WebChromeClient.FileChooserParams.parseResult(result.resultCode, result.data) else null
                    chooserCallback?.onReceiveValue(uris)
                    chooserCallback = null
                }
                BackHandler(enabled = webView?.canGoBack() == true) { webView?.goBack() }
                Surface(Modifier.fillMaxSize()) {
                    Box(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.systemBars)) {
                        AndroidView(
                            modifier = Modifier.fillMaxSize(),
                            factory = { context ->
                                WebView(context).apply {
                                    webView = this
                                    settings.javaScriptEnabled = true
                                    settings.domStorageEnabled = true
                                    settings.databaseEnabled = true
                                    settings.allowFileAccess = false
                                    settings.allowContentAccess = true
                                    CookieManager.getInstance().setAcceptCookie(true)
                                    CookieManager.getInstance().setAcceptThirdPartyCookies(this, false)
                                    webViewClient = object : WebViewClient() {
                                        override fun onPageFinished(view: WebView?, url: String?) {
                                            loading = false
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
                                    webChromeClient = object : WebChromeClient() {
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
                                    loadUrl(BuildConfig.API_BASE_URL)
                                }
                            }
                        )
                        if (loading) CircularProgressIndicator(Modifier.align(Alignment.Center))
                    }
                }
            }
        }
    }

    override fun onDestroy() {
        webView?.apply {
            stopLoading()
            loadUrl("about:blank")
            clearHistory()
            removeAllViews()
            destroy()
        }
        webView = null
        super.onDestroy()
    }
}
