using System;
using System.Reflection;
using UnityEngine;

namespace Luna2Varkt
{
    [KSPAddon(KSPAddon.Startup.EveryScene, false)]
    public class SuppressWhatsNewAddon : MonoBehaviour
    {
        private static readonly MethodInfo CloseMethod = typeof(WhatsNewDialog).GetMethod(
            "OnCloseButton",
            BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public
        );

        private void Update()
        {
            try
            {
                WhatsNewDialog[] dialogs = UnityEngine.Object.FindObjectsOfType<WhatsNewDialog>();
                if (dialogs != null && dialogs.Length > 0)
                {
                    for (int i = 0; i < dialogs.Length; i++)
                    {
                        WhatsNewDialog dlg = dialogs[i];
                        if (dlg != null)
                        {
                            Debug.Log("[SuppressWhatsNew] Closing active WhatsNewDialog via OnCloseButton()");
                            if (CloseMethod != null)
                            {
                                CloseMethod.Invoke(dlg, null);
                            }
                            else
                            {
                                Destroy(dlg.gameObject);
                            }
                        }
                    }
                }
            }
            catch (Exception ex)
            {
                Debug.LogWarning("[SuppressWhatsNew] Exception while closing WhatsNewDialog: " + ex);
            }
        }
    }
}
