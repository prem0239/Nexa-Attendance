import dlib
import numpy as np
import face_recognition_models
from sklearn.svm import SVC
import streamlit as st

from src.database.db import get_all_students



@st.cache_resource
def load_dlib_models():
    detector = dlib.get_frontal_face_detector()



    sp = dlib.shape_predictor(
        face_recognition_models.pose_predictor_model_location()
    )


    facerec = dlib.face_recognition_model_v1(
        face_recognition_models.face_recognition_model_location()
    )

    return detector, sp, facerec






def get_face_embeddings(image_np):
    detector, sp, facerec = load_dlib_models()
    faces = detector(image_np, 1) # reduce/increase the number ie. 1 to fast the calculation\

    encodings = []

    for face in faces:
        shape = sp(image_np,face)
        face_descriptor = facerec.compute_face_descriptor(image_np, shape, 1) #128 embedding

        encodings.append(np.array(face_descriptor))
    return encodings





@st.cache_resource
def get_trained_model():
    #X = embedding
    #Y = ids

    X = []
    y = []

    student_db = get_all_students()

    if not student_db:
        return None

    for student in student_db:
        embedding = student.get('face_embedding')
        if embedding:
            X.append(np.array(embedding))
            y.append(student.get('student_id'))

    if len(X) == 0:
        return 0

    clf = SVC(kernel='linear', probability=True, class_weight='balanced')

    try:
        clf.fit(X,y)
    except ValueError:
        pass

    return{'clf': clf,  'X': X,  "y": y}






def train_classifier():
    get_trained_model.clear()
    model_data = get_trained_model()
    return bool(model_data)




def predict_attendance(class_image_np):
    return match_face_embeddings(get_face_embeddings(class_image_np))


def match_face_embeddings(encoding):
    detected_student = {}

    model_data = get_trained_model()

    if not model_data:
        return detected_student, [], len(encoding)

    clf = model_data['clf']
    X   = model_data['X']
    y   = model_data['y']

    all_students = sorted(list(set(y)))



    for enc in encoding:
        distances = [np.linalg.norm(np.array(student_embedding) - enc) for student_embedding in X]
        best_idx = int(np.argmin(distances))
        best_match_score = distances[best_idx]

        resemblance_thresold = 0.55

        if best_match_score <= resemblance_thresold:
            predicted_id = int(y[best_idx])
            detected_student[predicted_id] = True
    
    return detected_student, all_students, len(encoding)