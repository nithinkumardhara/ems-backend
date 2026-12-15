
pipeline {

    agent {
        label 'windows-docker-fastapi'
    }

    options {
        timestamps()
        disableConcurrentBuilds()
        skipDefaultCheckout(true)
    }

    environment {
        IMAGE_NAME = 'nithinvajra/ems-backend'
    }

    stages {

        // STAGE 1: CHECKOUT SOURCE CODE
        stage('Checkout Source Code') {

            steps {

                checkout scm

                script {
                    env.IMAGE_TAG = env.BUILD_NUMBER
                }

                echo 'GitHub source code downloaded successfully'
                echo "Docker image tag: ${env.IMAGE_TAG}"
            }
        }

        // STAGE 2: BUILD DOCKER IMAGE
        stage('Build Docker Image') {

            steps {

                bat '''
                    @echo off

                    echo Checking Docker connection...

                    docker version

                    if errorlevel 1 exit /b 1

                    echo Building FastAPI Docker image...

                    docker build --pull -t %IMAGE_NAME%:%IMAGE_TAG% .

                    if errorlevel 1 exit /b 1

                    echo Docker image built successfully.
                '''
            }
        }

        // STAGE 3: LOGIN AND PUSH TO DOCKER HUB
        stage('Push Docker Image') {

            steps {

                withCredentials([
                    usernamePassword(
                        credentialsId: 'dockerhub-credentials',
                        usernameVariable: 'DOCKER_HUB_USERNAME',
                        passwordVariable: 'DOCKER_HUB_PASSWORD'
                    )
                ]) {

                    bat '''
                        @echo off

                        echo Logging in to Docker Hub...

                        echo %DOCKER_HUB_PASSWORD% | docker login -u "%DOCKER_HUB_USERNAME%" --password-stdin

                        if errorlevel 1 exit /b 1

                        echo Docker Hub login successful.

                        echo Pushing versioned Docker image...

                        docker push %IMAGE_NAME%:%IMAGE_TAG%

                        if errorlevel 1 exit /b 1

                        echo Creating latest image tag...

                        docker tag %IMAGE_NAME%:%IMAGE_TAG% %IMAGE_NAME%:latest

                        if errorlevel 1 exit /b 1

                        echo Pushing latest image...

                        docker push %IMAGE_NAME%:latest

                        if errorlevel 1 exit /b 1

                        echo Docker images pushed successfully.
                    '''
                }
            }
        }

    }

    post {

        success {

            echo '======================================'
            echo 'CI PIPELINE COMPLETED SUCCESSFULLY'
            echo '======================================'

            echo "Published image: nithinvajra/ems-backend:${env.BUILD_NUMBER}"
        }

        failure {

            echo 'CI PIPELINE FAILED'
            echo 'Please check the Jenkins Console Output.'
        }

        always {

            echo 'Cleaning Docker Hub login session...'

            bat(
                returnStatus: true,
                script: 'docker logout'
            )

            echo 'Pipeline execution finished.'
        }
    }
}
