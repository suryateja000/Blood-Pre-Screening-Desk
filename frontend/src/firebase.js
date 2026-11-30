import { initializeApp } from "firebase/app";
import { connectAuthEmulator, getAuth, signInWithCustomToken } from "firebase/auth";
import { connectFirestoreEmulator, getFirestore } from "firebase/firestore";

const firebaseConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY || "demo-api-key",
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN || "demo-blood-prescreen.firebaseapp.com",
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID || "demo-blood-prescreen",
  appId: import.meta.env.VITE_FIREBASE_APP_ID || "1:000000000000:web:demo",
};

const app = initializeApp(firebaseConfig);
export const auth = getAuth(app);
export const db = getFirestore(app);

const useEmulator = String(import.meta.env.VITE_USE_EMULATOR || "false").toLowerCase() === "true";
let emulatorConnected = false;

if (useEmulator && !emulatorConnected) {
  try {
    connectAuthEmulator(auth, "http://127.0.0.1:9099", { disableWarnings: true });
    connectFirestoreEmulator(db, "127.0.0.1", 8080);
    emulatorConnected = true;
  } catch {
    // already connected in HMR
  }
}

export async function signInCoordinatorWithToken(customToken) {
  if (!customToken || customToken.startsWith("demo-custom-token:")) {
    return { mode: "backend-session" };
  }
  try {
    await signInWithCustomToken(auth, customToken);
    return { mode: "firebase-auth" };
  } catch {
    return { mode: "backend-session" };
  }
}
