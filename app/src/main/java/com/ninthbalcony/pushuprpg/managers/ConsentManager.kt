package com.ninthbalcony.pushuprpg.managers

import android.app.Activity
import android.util.Log
import com.google.android.ump.ConsentInformation
import com.google.android.ump.ConsentRequestParameters
import com.google.android.ump.UserMessagingPlatform

/**
 * GDPR / UK consent via Google UMP. Message text is configured in AdMob
 * (Privacy & messaging). Outside EEA/UK the form is simply not shown.
 */
class ConsentManager(activity: Activity) {
    private val info: ConsentInformation =
        UserMessagingPlatform.getConsentInformation(activity)

    val canRequestAds: Boolean get() = info.canRequestAds()

    val privacyOptionsRequired: Boolean
        get() = info.privacyOptionsRequirementStatus ==
            ConsentInformation.PrivacyOptionsRequirementStatus.REQUIRED

    /** Calls [onReady] once (possibly immediately) when ads may be requested. */
    fun gather(activity: Activity, onReady: () -> Unit) {
        var done = false
        fun finish() {
            if (!done && info.canRequestAds()) { done = true; onReady() }
        }
        info.requestConsentInfoUpdate(
            activity,
            ConsentRequestParameters.Builder().build(),
            {
                UserMessagingPlatform.loadAndShowConsentFormIfRequired(activity) { err ->
                    if (err != null) Log.w(TAG, "Consent form: ${err.message}")
                    finish()
                }
            },
            { err ->
                Log.w(TAG, "Consent info update failed: ${err.message}")
                finish() // may still be allowed from a previous session
            }
        )
        finish() // returning user: consent already stored
    }

    fun showPrivacyOptions(activity: Activity, onClosed: () -> Unit = {}) {
        UserMessagingPlatform.showPrivacyOptionsForm(activity) { err ->
            if (err != null) Log.w(TAG, "Privacy options: ${err.message}")
            onClosed()
        }
    }

    private companion object { const val TAG = "ConsentManager" }
}
